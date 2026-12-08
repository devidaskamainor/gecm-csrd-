# SSP Reference Analysis (`https://ssp.karnataka.gov.in/`)

## 1. Investigation Summary & Methodology
This analysis was conducted using the **REA (`rea`) MCP server** (`capture_browser_scenario` and `inspect_analysis_view`) against `https://ssp.karnataka.gov.in/` using Chromium `158.0.8127.108` at `1280x720` viewport, without bypassing authentication or security controls.

- **Verified Accessible Target:** `https://ssp.karnataka.gov.in/` (loaded in `2129ms`–`4474ms`, complete DOM, accessibility tree, and viewport screenshot captured).
- **Interactive Verification:** Tested tab switching (`Last Dates to apply for scholarship in FY 2026-27`, `Scholarship Scheme Details`, `Application Submission Process`) and main navigation dropdown expansion (`Student Logins`).
- **Screenshot Artifact:** [ssp_homepage.png](file:///c:/Users/Devidas/Downloads/MiniProject-Team-13@/docs/ssp_homepage.png)

---

## 2. Verified Page Structure & Components

### A. Top Utility Bar (Accessibility & Quick Links)
- Deep navy-blue full-width bar at the very top.
- Left links: `Skip to Content` (`#maincontent`), `Screen Reader`, `Downloads`, `RTI`.
- Right controls: Inline `Search this page` input with Previous/Next result buttons, Language switcher (`ಕನ್ನಡ` / `English`), and `Accessibility Settings` button.

### B. Institutional Header
- Clean white horizontal band with three-column layout:
  - Left & Right: Institutional/leadership highlights with circular portraits and thin gold/brown underline accents.
  - Center: Official emblem paired with organization name and department subtitle.

### C. Primary Navigation Bar
- Full-width deep navy-blue bar with FontAwesome icons + labels and dropdown menus:
  - `Home`
  - `Department` (dropdown)
  - `Student Logins` (dropdown — verified to expand a list of portal login/registration links)
  - `Sponsoring Department login` (dropdown)
  - `University/ Institutional login` (dropdown)
  - `Hostel Portals` (dropdown)
  - `Important Links` (dropdown)

### D. Hero Banner & Quick Actions
- Rounded-corner (`~16px`) hero banner with soft blue/slate gradient, formal serif heading (`Karnataka State Scholarship Portal`), thin gold divider lines with diamond accents, and a circular gold-ringed illustration on the right.
- Floating `Jump to page contents` button on the right edge and `Session IP` pill at bottom-left.
- **Quick Actions Strip:** 3 prominent action cards/links (`Do you have SSP ID?`, `Postmatric Student Login`, `Prematric Student Login`).

### E. Tabbed Information & Notice Board
- **Left/Main Column:** Tabbed interface (`tablist`) with 3 tabs (`Last Dates`, `Scheme Details`, `Application Submission Process`) and category toggle buttons (`Postmatric`, `Prematric`), displaying structured cards with status badges (e.g., `58 Days left`, `Date is Over`).
- **Right/Adjacent Column:** `Notice Board` region with pause/play scroll control and linked announcements.

### F. Statistics Strip & Portal Services
- **Statistics Strip:** High-contrast metric callouts (`35 lakhs+ Students Benefited Every Year`, `19 Departments`, `60+ Active Schemes`).
- **Portal Information & Services:** 3-column card grid (`About Us` with scroll controls, `Student Logins` list, `Sponsoring Department login` list).
- **Contact Us & Footer:** Department helpline cards (`mailto:` and phone numbers), partner/standards badge strip, and dark footer with `Website Policies`, `Terms & Conditions`, `Sitemap`, `Help`, `Feedback`, `About`, portal last-updated date, visitor counter, and copyright notice.

---

## 3. Technical & Design Specifications Observed

| Aspect | Observed in SSP DOM |
| :--- | :--- |
| **CSS Framework** | Bootstrap (`css/bootstrap.min.css`), FontAwesome (`CSS/fontawesome/css/all.css`), custom `css/hpstyles.css?v=7.5` |
| **JS Stack** | jQuery (`scripts/jquery.min.js`), Bootstrap Bundle (`scripts/bootstrap.bundle.min.js`) |
| **Primary Palette** | Deep Navy (`#084298`, `#142F7B`-range header/nav), Teal/Cyan (`#0F5757`, `#087783`), Soft Ice (`#edf7f8`, `#E8F3F3`) |
| **Semantic Colors** | Primary `#0D6EFD`, Success `#198754` / `#059669` (`#ECFDF5`), Warning `#FFC107` / `#D97706` (`#FFFBEB`), Danger `#DC3545` / `#DC2626` |
| **Neutrals** | `#FFFFFF`, `#EBEAEA`, `#C6C6C6`, `#8E8E8E`, `#606060`, `#64748b`, `#150202` |
| **Accessibility** | Skip-to-content link, ARIA roles (`navigation`, `main`, `tablist`, `tabpanel`, `region`), semantic headings (`h1`–`h3`), accessible button labels |

---

## 4. Inaccessible Pages & Scope Boundaries
- **`https://ssp.postmatric.karnataka.gov.in/post_sa_2627/login`:** Attempted passive navigation via `capture_browser_scenario`; navigation failed before initial state was captured (external subdomain/WAF/session-gated endpoint).
- **Authenticated Dashboards & Internal Forms:** Not accessed, in compliance with the rule not to bypass authentication or security controls.

---

## 5. Design Assumptions for Our College Portal
1. **Original Institutional Branding:** We will adapt SSP's authoritative government-portal layout (top utility bar, institutional header, navy navigation bar, gold-accented hero banner, quick actions, tabbed info + notice board, stats strip, 3-column portal cards, and structured footer) for an original college brand: **Visvesvaraya Institute of Technology & Sciences (VITS) — Centralized Students Records & Document Issuance System**.
2. **Role-Specific Dashboards:** Since SSP's internal dashboards are behind login, we will design four cohesive Bootstrap 5 sidebar dashboards (Student, HOD, Principal, Admin) using the exact same navy/teal/gold/semantic color palette and card/table grammar.
3. **Domain Logic:** All scholarship logic is replaced with the 4-role academic record and document issuance workflow (Bonafide, Study, Transfer Certificate, Marks Card) with multi-stage approval, PDF generation, analytics, and QR verification.
