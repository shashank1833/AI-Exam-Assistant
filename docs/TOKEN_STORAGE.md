# Token Storage Architecture & Security Confirmation

This document provides a security assessment, architectural explanation, and confirmation of JWT token storage in the **AI-Powered Exam Assistant and Evaluation System**.

---

## 1. Executive Summary & Confirmation

| Security Dimension | Current Implementation | Status |
|---|---|---|
| **Storage Mechanism** | `sessionStorage` (Scoped to tab/window) | **CONFIRMED & HARDENED** |
| **Transmission Protocol** | `Authorization: Bearer <JWT>` HTTP Header | **CONFIRMED & HARDENED** |
| **Ambient Cookie Exposure** | 0 ambient auth cookies (Zero CSRF vulnerability) | **CONFIRMED & VERIFIED** |
| **Shared Machine Safety** | Auto-purged when tab / browser window closes | **CONFIRMED & HARDENED** |
| **XSS Mitigation** | Strict Content Security Policy (`script-src 'self'`) | **CONFIRMED & ACTIVE** |
| **Token Expiry** | 24 Hours (`ACCESS_TOKEN_EXPIRE_MINUTES = 1440`) | Configurable in `.env` |

---

## 2. Why `sessionStorage` Over `localStorage` for Exams

### 2.1 Shared Machine & University Computer Lab Isolation
In university examination halls, libraries, and testing centers, multiple students often use the same workstation in consecutive exam windows.
- **The Problem with `localStorage`**: `localStorage` persists on disk indefinitely. If a student forgets to explicitly click "Logout" and merely closes the tab, the next user could navigate to the platform and immediately inherit the previous candidate's active session.
- **The `sessionStorage` Protection**: `sessionStorage` is tied directly to the browser window and process lifecycle. As soon as the tab or browser is closed, the token is permanently destroyed from memory and disk.

### 2.2 Cross-Tab & Multi-Exam Contamination Prevention
`sessionStorage` is strictly scoped to the active browser tab. If a student attempts to open multiple tabs, each tab operates independently, preventing state and answer overwrite race conditions.

### 2.3 Page Refresh Resilience
During an active exam, if a student accidentally presses `F5` or reloads the browser, `sessionStorage` preserves the token within the same tab, allowing the candidate to seamlessly resume their exam countdown without losing progress.

---

## 3. Threat Model & Defense In Depth

```
                                [ Threat Vectors ]
                                        │
        ┌───────────────────────────────┼───────────────────────────────┐
        ▼                               ▼                               ▼
 [ Cross-Site Scripting ]      [ Cross-Site Request ]     [ Machine Abandonment ]
          (XSS)                   Forgery (CSRF)               (Left Open)
        │                               │                               │
        ▼                               ▼                               ▼
 [ Backend CSP Header ]        [ Header-Only Auth ]       [ sessionStorage Scope ]
 · script-src 'self'           · No ambient cookies       · Zero cross-tab leaks
 · frame-ancestors 'none'      · Malicious <form> fails   · Auto-purged on close
```

### 3.1 CSRF Immunity
Because the backend expects `Authorization: Bearer <JWT>` in HTTP request headers, cross-origin requests forged via `<img>`, `<iframe>`, or `<form action="...">` are incapable of authenticating because browsers never attach custom authorization headers to ambient cross-origin requests.

### 3.2 XSS Defense
1. **CSP Header**: Injected on every response via `SecurityHeadersMiddleware`:
   ```http
   Content-Security-Policy: default-src 'self'; img-src 'self' data: blob:; script-src 'self'; style-src 'self' 'unsafe-inline';
   ```
2. **React DOM Auto-Escaping**: React automatically escapes all dynamic content strings before injecting into JSX, preventing script injection in answer feedback and question rendering.

---

## 4. Production Recommendations for High-Stakes Institutional Deployment

For multi-thousand student synchronized university exams:
1. **Short-Lived Access Tokens (15-60 min)**: Reduce `ACCESS_TOKEN_EXPIRE_MINUTES` to the duration of the exam plus a 15-minute buffer.
2. **Secure Context Enforced**: Ensure the frontend is served exclusively over HTTPS (`HSTS` is already enabled in the backend middleware).
3. **Lockdown Browser Integration**: When deployed alongside Safe Exam Browser (SEB) or kiosk software, `sessionStorage` guarantees a clean state on every session restart.
