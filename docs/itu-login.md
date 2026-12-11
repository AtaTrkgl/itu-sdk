# ITU login (girisv3) across sites

Checked on 2026-12-10 in Chrome with Kepler (obs.itu.edu.tr), Ninova (ninova.itu.edu.tr) and Portal (portal.itu.edu.tr).

## Summary

**ITU sites share the login page, not a token.** Every site sends you to the same
`https://girisv3.itu.edu.tr/Login.aspx`, but after login each site gets its own ticket and keeps its own session.
A token from one site (e.g. Kepler's JWT) is useless on another.

## Flow

1. The site's login URL redirects to girisv3:
   `https://girisv3.itu.edu.tr/Login.aspx?subSessionId=<id>&currentURL=<site login URL, url-encoded>`
   - Kepler: start at `https://obs.itu.edu.tr/ogrenci/`
   - Ninova: start at `https://ninova.itu.edu.tr/Login.aspx?ReturnUrl=/kampus`
2. Same form on every site: visible inputs `ctl00$ContentPlaceHolder1$tbUserName` (text),
   `ctl00$ContentPlaceHolder1$tbPassword` (password), `ctl00$ContentPlaceHolder1$btnLogin` (submit).
   Students with several ITU accounts get an extra `SelectIdentity` page.
3. girisv3 redirects back to the site (`currentURL`), and the site sets its own cookies.

So one login routine (`src/itu/itu_session.py`) works for any site: only the start URL and the
"logged in" check change.

### Logging in with plain HTTP

This is how `ITUSession` logs in. No browser is needed: every step is an ordinary HTTP redirect or form post (checked 2026-12-11).

1. `GET <site login URL>` and follow the 302s to `girisv3.itu.edu.tr/Login.aspx?subSessionId=…&currentURL=…`.
   girisv3 sets `ASP.NET_SessionId` and `cookieCheck`.
2. `POST` the form back to its `action` (`./Login.aspx?subSessionId=…&currentURL=…`) with every hidden input
   unchanged (`__VIEWSTATE`, `__VIEWSTATEGENERATOR`, `__EVENTVALIDATION`, `__EVENTTARGET`, `__EVENTARGUMENT`,
   `hfAppName`, `hfToken`, `hfVerifier`, `hfCode`, `hfState`) plus `tbUserName`, `tbPassword` and
   `btnLogin` (= the button's value).
   - `hfToken/hfVerifier/hfCode/hfState` are only filled by the e-Devlet/Facebook login buttons; for a password login they stay empty.
   - The page's JavaScript only disables the button against double clicks and shows a 5-minute timeout. No captcha, no client-side encryption.
3. girisv3 sends the browser back to `currentURL`, where the site sets its own cookies. A wrong password
   returns the form again with an error message.
4. With the girisv3 cookies still in the same `requests.Session`, the next site's login URL comes straight back
   without the form, so the password is posted once.

Confirmed with a real login on 2026-12-11 (Kepler and Ninova). The client also follows meta refreshes,
JS `location =` redirects and self-submitting forms, and answers the `SelectIdentity` page (students with
several ITU accounts) with an ASP.NET postback; that page hasn't been seen with a real account yet.
Anything else stops the login with an `ITULoginError` naming the page.

The earlier Selenium login (ported from https://github.com/AtaTrkgl/itu-ders-secici) was removed once the
HTTP login worked.

## What each site keeps

| Site | Session | Notes |
|---|---|---|
| Kepler (obs) | HttpOnly cookies (not readable from page JS) + a JWT from `GET /ogrenci/auth/jwt` | The JWT is sent as `Authorization: Bearer` to `/api/...`. Lasts about 5.4 h. |
| Ninova | `ITUGirisV3` cookie (host-only, about 2 KB of hex, session cookie) plus HttpOnly cookies | No bearer token; pages are server-rendered HTML. |
| Portal | its own `ITUGirisV3` cookie (host-only, different value from Ninova's) | |

- `ITUGirisV3` is **host-only** (no `Domain` attribute), so it isn't shared between subdomains,
  and its value differs per site. It looks like a per-site encrypted ticket issued by girisv3.
- Logout link on the sites: `https://girisv3.itu.edu.tr/Logout.aspx` (avoid while scraping).

**girisv3 remembers the login for the rest of the session (checked 2026-12-11).** After logging in to Kepler,
opening Ninova's login URL went straight back to Ninova without showing the form, so
`ITUSession.login(kepler, ninova)` posts the password once. (Earlier in normal Chrome, Ninova did ask
again; that was probably a girisv3 session that had already expired.)
