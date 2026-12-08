import os
import mysql.connector
from werkzeug.security import generate_password_hash
from config import Config


def initialize_database():
    schema_path = os.path.join(os.path.dirname(__file__), "schema.sql")
    with open(schema_path, "r", encoding="utf-8") as f:
        schema_sql = f.read()

    conn = mysql.connector.connect(
        host=Config.MYSQL_HOST,
        port=Config.MYSQL_PORT,
        user=Config.MYSQL_USER,
        password=Config.MYSQL_PASSWORD,
        charset="utf8mb4",
        collation="utf8mb4_unicode_ci",
    )
    cursor = conn.cursor()
    try:
        for statement in schema_sql.split(";"):
            stmt = statement.strip()
            if stmt:
                cursor.execute(stmt)
        conn.commit()
    finally:
        cursor.close()
        conn.close()


def seed_sample_data():
    conn = mysql.connector.connect(
        host=Config.MYSQL_HOST,
        port=Config.MYSQL_PORT,
        user=Config.MYSQL_USER,
        password=Config.MYSQL_PASSWORD,
        database=Config.MYSQL_DATABASE,
        charset="utf8mb4",
        collation="utf8mb4_unicode_ci",
    )
    cursor = conn.cursor(dictionary=True)
    try:
        # 1. Courses / Departments Offered (UG & PG)
        departments = [
            ("AIDS", "B.E. - Artificial Intelligence and Data Science"),
            ("CSE", "B.E. - Computer Science and Engineering"),
            ("CV", "B.E. - Civil Engineering"),
            ("ECE", "B.E. - Electronics and Communication Engineering"),
            ("EEE", "B.E. - Electrical and Electronics Engineering"),
            ("ME", "B.E. - Mechanical Engineering"),
            ("PG_CV", "M.Tech - Civil Engineering (PG)"),
            ("PG_CT", "M.Tech - Construction Technology (PG)"),
            ("PG_ME", "M.Tech - Mechanical Engineering (PG)"),
            ("PG_MD", "M.Tech - Machine Design (PG)"),
        ]
        for code, name in departments:
            cursor.execute(
                """
                INSERT INTO departments (code, name) VALUES (%s, %s)
                ON DUPLICATE KEY UPDATE name = VALUES(name)
                """,
                (code, name),
            )
        conn.commit()

        cursor.execute("SELECT id, code FROM departments")
        dept_map = {row["code"]: row["id"] for row in cursor.fetchall()}

        # 2. Document Types
        doc_types = [
            (
                "BONAFIDE",
                "Bonafide Certificate",
                "Certifies that the applicant is a bonafide student of the institution for the current academic year.",
                2,
                0,
            ),
            (
                "STUDY",
                "Study Certificate",
                "Official certificate confirming the student's period of study, branch, and semester.",
                3,
                0,
            ),
            (
                "TRANSFER",
                "Transfer Certificate",
                "Official Transfer Certificate (TC) issued upon course completion or institution transfer.",
                5,
                1,
            ),
            (
                "MARKS_CARD",
                "Marks Card",
                "Consolidated or semester-wise official statement of marks and grades.",
                4,
                0,
            ),
        ]
        for code, name, desc, days, req_doc in doc_types:
            cursor.execute(
                """
                INSERT IGNORE INTO document_types
                    (code, name, description, processing_days, requires_supporting_doc)
                VALUES (%s, %s, %s, %s, %s)
                """,
                (code, name, desc, days, req_doc),
            )
        conn.commit()

        # 3. Demo Users (Admin, Principal, HODs, Students)
        demo_users = [
            ("admin", "admin@gecm.edu.in", "Admin@123", "admin", "Dr. Ramesh Kulkarni (Admin)", None),
            ("principal", "principal@gecm.edu.in", "Principal@123", "principal", "Dr. Rajanna S (Principal)", None),
            ("hod_cse", "hod.cse@gecm.edu.in", "Hod@123", "hod", "Dr. Raghu MN (HOD - CSE)", dept_map["CSE"]),
            ("hod_aids", "hod.aids@gecm.edu.in", "Hod@123", "hod", "Dr. Vikram Hegde (HOD - AI & DS)", dept_map["AIDS"]),
            ("hod_ece", "hod.ece@gecm.edu.in", "Hod@123", "hod", "Dr. Suresh Patil (HOD - ECE)", dept_map["ECE"]),
        ]
        for username, email, raw_pw, role, full_name, dept_id in demo_users:
            cursor.execute("SELECT id FROM users WHERE username = %s", (username,))
            if not cursor.fetchone():
                cursor.execute(
                    """
                    INSERT INTO users (username, email, password_hash, role, full_name, department_id, email_verified, onboarding_completed)
                    VALUES (%s, %s, %s, %s, %s, %s, 1, 1)
                    """,
                    (username, email, generate_password_hash(raw_pw), role, full_name, dept_id),
                )
        conn.commit()
    finally:
        cursor.close()
        conn.close()


if __name__ == "__main__":
    initialize_database()
    seed_sample_data()
    print("Database initialized and seeded successfully (staff, departments, and document types).")
