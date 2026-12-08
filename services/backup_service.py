import hashlib
import os
import time
from datetime import datetime
import mysql.connector
from config import Config
from services.logger import log_app_error, get_logger
from services.security import get_fernet, safe_resolve_path


def _sql_literal(val):
    if val is None:
        return "NULL"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, (bytes, bytearray)):
        return "X'" + val.hex() + "'"
    s = str(val).replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace("\r", "\\r")
    return f"'{s}'"


def _write_sha256_sidecar(file_path: str, data_bytes: bytes):
    digest = hashlib.sha256(data_bytes).hexdigest()
    with open(f"{file_path}.sha256", "w", encoding="utf-8") as sf:
        sf.write(digest)
    return digest


def create_database_backup(encrypt: bool = True):
    os.makedirs(Config.BACKUP_FOLDER, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    ext = ".sql.enc" if encrypt else ".sql"
    filename = f"backup_{Config.MYSQL_DATABASE}_{ts}{ext}"
    backup_path = os.path.join(Config.BACKUP_FOLDER, filename)

    conn = mysql.connector.connect(
        host=Config.MYSQL_HOST,
        port=Config.MYSQL_PORT,
        user=Config.MYSQL_USER,
        password=Config.MYSQL_PASSWORD,
        database=Config.MYSQL_DATABASE,
        charset="utf8mb4",
    )
    cursor = conn.cursor()
    try:
        chunks = [
            f"-- Database Backup: {Config.MYSQL_DATABASE}\n",
            f"-- Created At: {datetime.now().isoformat()}\n\n",
            "SET FOREIGN_KEY_CHECKS=0;\n\n",
        ]

        cursor.execute("SHOW TABLES")
        tables = [row[0] for row in cursor.fetchall()]

        for table in tables:
            cursor.execute(f"SHOW CREATE TABLE `{table}`")
            create_sql = cursor.fetchone()[1]
            chunks.append(f"DROP TABLE IF EXISTS `{table}`;\n")
            chunks.append(f"{create_sql};\n\n")

            cursor.execute(f"SELECT * FROM `{table}`")
            rows = cursor.fetchall()
            if rows:
                col_names = ", ".join(f"`{col[0]}`" for col in cursor.description)
                for row in rows:
                    vals = ", ".join(_sql_literal(v) for v in row)
                    chunks.append(f"INSERT INTO `{table}` ({col_names}) VALUES ({vals});\n")
                chunks.append("\n")

        chunks.append("SET FOREIGN_KEY_CHECKS=1;\n")
        raw_bytes = "".join(chunks).encode("utf-8")

        if encrypt:
            payload = get_fernet(Config.BACKUP_ENCRYPTION_KEY or Config.SECRET_KEY).encrypt(raw_bytes)
        else:
            payload = raw_bytes

        with open(backup_path, "wb") as f:
            f.write(payload)
        _write_sha256_sidecar(backup_path, payload)

        enforce_retention_policy()
        get_logger().info("DATABASE_BACKUP_CREATED file=%s encrypted=%s", filename, encrypt)
        return True, filename
    except Exception as exc:
        log_app_error("create_database_backup", exc)
        return False, str(exc)
    finally:
        cursor.close()
        conn.close()


def verify_backup_integrity(filename: str):
    """Verify SHA-256 sidecar and decryptability (if .sql.enc) without modifying DB."""
    abs_path = safe_resolve_path(Config.BACKUP_FOLDER, filename)
    if not abs_path or not os.path.isfile(abs_path):
        return False, "Backup file not found."
    try:
        with open(abs_path, "rb") as f:
            payload = f.read()
        actual_hash = hashlib.sha256(payload).hexdigest()
        sidecar = f"{abs_path}.sha256"
        if os.path.isfile(sidecar):
            with open(sidecar, "r", encoding="utf-8") as sf:
                expected_hash = sf.read().strip()
            if expected_hash and expected_hash != actual_hash:
                return False, "SHA-256 integrity mismatch: backup may be corrupted or tampered."

        if filename.endswith(".sql.enc"):
            decrypted = get_fernet(Config.BACKUP_ENCRYPTION_KEY or Config.SECRET_KEY).decrypt(payload)
            if b"SET FOREIGN_KEY_CHECKS" not in decrypted:
                return False, "Decrypted backup structure invalid."
        elif filename.endswith(".sql"):
            if b"SET FOREIGN_KEY_CHECKS" not in payload and b"CREATE TABLE" not in payload:
                return False, "SQL backup structure invalid."
        else:
            return False, "Unsupported backup format."
        return True, actual_hash
    except Exception as exc:
        log_app_error("verify_backup_integrity", exc)
        return False, "Backup integrity or decryption check failed."


def enforce_retention_policy():
    os.makedirs(Config.BACKUP_FOLDER, exist_ok=True)
    now = time.time()
    max_age_sec = Config.BACKUP_RETENTION_DAYS * 86400
    files = []
    for name in os.listdir(Config.BACKUP_FOLDER):
        if name.endswith(".sql") or name.endswith(".sql.enc"):
            full = os.path.join(Config.BACKUP_FOLDER, name)
            stat = os.stat(full)
            if (now - stat.st_mtime) > max_age_sec:
                os.remove(full)
                sidecar = f"{full}.sha256"
                if os.path.exists(sidecar):
                    os.remove(sidecar)
            else:
                files.append((stat.st_mtime, full))

    files.sort(reverse=True)
    for _, old_path in files[Config.BACKUP_MAX_FILES:]:
        os.remove(old_path)
        sidecar = f"{old_path}.sha256"
        if os.path.exists(sidecar):
            os.remove(sidecar)


def list_backups():
    os.makedirs(Config.BACKUP_FOLDER, exist_ok=True)
    items = []
    for name in os.listdir(Config.BACKUP_FOLDER):
        if name.endswith(".sql") or name.endswith(".sql.enc"):
            full = os.path.join(Config.BACKUP_FOLDER, name)
            stat = os.stat(full)
            items.append(
                {
                    "filename": name,
                    "encrypted": name.endswith(".sql.enc"),
                    "has_integrity_hash": os.path.isfile(f"{full}.sha256"),
                    "size_kb": round(stat.st_size / 1024, 2),
                    "created_at": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                }
            )
    items.sort(key=lambda x: x["created_at"], reverse=True)
    return items
