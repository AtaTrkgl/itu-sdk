# itu-sdk

[🇹🇷 Türkçe](https://github.com/AtaTrkgl/itu-sdk/blob/main/README.tr.md)

Python SDK, command-line tool and AI-agent skill for Istanbul Technical University's websites:

| Service | Site | What you get |
|---|---|---|
| `kepler` | Kepler / OBS (obs.itu.edu.tr) | profile, GPA, letter and in-term grades, weekly schedule, final exams, attendance, transcripts, graduation progress, course registration |
| `ninova` | Ninova (ninova.itu.edu.tr) | courses, announcements, assignments, files, grades, attendance |
| `yardim` | [ITU Yardım](https://yardim.itu.edu.tr) | help desk: FAQ search, your help tickets, open and answer tickets |
| `portal` | [ITU Portal](https://portal.itu.edu.tr) | cafeteria menu, campus card balance and transactions, notifications, internet quota, dormitory, scholarships, internships, parking |
| `helper` | [ITU Helper](https://github.com/itu-helper/data) public data | course catalog, prerequisites, programme course plans, this term's CRNs, instructors, rooms, free seats (no login) |

Logging in is plain HTTP through ITU's SSO (girisv3), no browser needed.

## Install

Python 3.10+. The install scripts install the package for your user **and put the `itu` command on PATH**:

```powershell
# Windows (PowerShell), from a clone of this repo
.\install.ps1 -Source . -Skills        # -Skills also installs the AI-agent skill
```

```bash
# macOS / Linux
./install.sh . --skills
```

Without `-Source` / a path they install `itu-sdk` from PyPI (once published).

Installing with pip directly works too, but pip can't change PATH. Afterwards run:

```bash
pip install --user itu-sdk             # or: pip install --user -e .
python -m itu_sdk setup                # adds the folder with `itu` to your PATH
```

`itu setup` appends the folder to your user PATH on Windows (registry `HKCU\Environment`), or adds an
`export PATH=...` line to `~/.profile`, `~/.bashrc` and `~/.zshrc` on macOS/Linux. It does nothing inside a
virtual environment, where activation already puts `itu` on PATH. `itu setup --check` only reports.
Open a new terminal afterwards (and restart AI agent apps). `python -m itu_sdk ...` runs the CLI even without PATH.

[pipx](https://pipx.pypa.io) also works: `pipx install itu-sdk` then `pipx ensurepath`.

## Command line: `itu`

```bash
itu login                                  # asks for username + password; password goes to the OS keyring
itu whoami
itu identity                               # changed major / double major: show or pick which one to use
itu                                        # interactive explorer (menus, pickers)

itu list                                   # every method, grouped
itu kepler getPersonalInfo                 # camelCase, snake_case and kebab-case all work
itu kepler get_letter_grades               # semester_id defaults to the current semester
itu kepler get_term_grades --class-id 123456
itu kepler get_transcript_en --save      # writes the PDF to your Downloads folder
itu ninova get_assignments "BLG 101E"      # course by code, CRN or /Sinif/... path
itu helper search_lessons --course BLG --day tuesday --available-only
itu portal get_food_menu --meal dinner           # cafeteria menu
itu yardim search_faq transkript                 # help-desk FAQs
itu helper prerequisites "BLG 456E"         # what you need before taking a course
itu helper course_plan YZVE                # a programme's semester-by-semester plan
itu helper building Bilgisayar             # code or name: "BBB" works too
itu kepler get_final_exams --help          # parameters and docs of one method
itu logout
```

Options (any position): `--json` raw JSON on stdout · `--save` write results/PDFs to files (`--save=DIR` for another folder) ·
`--full` keep base64 blobs · `-y/--yes` confirm methods that change data · `-v` debug logging.

Exit codes: `0` ok, `1` ITU/API error, `2` usage error, `3` not logged in.

Methods that change data (`kepler register_courses`, `save_contact`, `delete_contact`) only run with `--yes`.

Downloaded and saved files go to your Downloads folder (e.g. `C:\Users\you\Downloads`),
unless you pass `--save=DIR` or set `ITU_DOWNLOAD_DIR`. Existing files are never overwritten (`file (1).pdf`).
The printed path is a clickable link in terminals that support links (Windows Terminal, VS Code, iTerm2, most Linux terminals).

### Where the login is kept

- Username: `config.json` in the user config folder (`platformdirs`, e.g. `%LOCALAPPDATA%\itu-sdk` on Windows).
- Password: the OS keyring (Windows Credential Manager, macOS Keychain, Secret Service). Never written to a file.
- Session cookies + Kepler token: `session.json` in the user cache folder, so commands don't log in every time.
- `ITU_USERNAME` / `ITU_PASSWORD` environment variables override the saved login (useful for CI / servers without a keyring).
- `ITU_SDK_HOME` puts both files in one folder.

### Changed major? Several identities

If your account has more than one student record (you transferred to another major, or have a double major),
Kepler asks which identity to use after logging in. `itu login` and the explorer show the list and ask; the
choice is saved, and `itu identity <student-no>` (or `itu identity` to see the list) changes it later.
`ITU_STUDENT_NO` overrides it. In Python: `ItuSDK(user, password, student_no="...")`, or
`choose_identity=lambda identities: ...`. Without a choice, logging in raises `IdentityChoiceRequired`
(its `.identities` lists the options; `--json` prints them with `"error": "identity_choice_required"`).

## Python

```python
from itu_sdk import ItuSDK

sdk = ItuSDK("username", "password")
sdk.kepler.get_personal_info()
sdk.kepler.get_letter_grades(sdk.kepler.current_semester_id())
sdk.ninova.get_all_assignments()
sdk.helper.search_courses("robot")
```

After `itu login` (or with the environment variables set) there are module-level shortcuts:

```python
import itu_sdk

itu_sdk.kepler.get_weekly_schedule(itu_sdk.kepler.current_semester_id())
itu_sdk.ninova.get_grades("BLG 101E")
itu_sdk.helper.lesson("21345")          # ITU Helper works without a login

itu_sdk.login("username", "password")   # same as `itu login`
ItuSDK.from_saved()                     # a client from the saved login
```

Errors: `ITULoginError`, `KeplerAPIError` (`status_code`, `body`), `NinovaAPIError`, `NotLoggedInError`; all subclass `ItuError`.

`from itu_sdk import registry` lists every method with its parameters; the CLI, the explorer and the agent skill are built from it.

## AI agents (Claude, GPT/Codex, Gemini)

The package ships an [Agent Skill](https://agentskills.io) (`SKILL.md` + per-service method references) that
teaches an agent to use the `itu` CLI: checking the login, calling methods with `--json`, finding IDs,
reading Turkish field names, and asking before anything that changes data.

```bash
itu login                                  # the agent never handles your password
itu skills install                         # Claude Code, Codex and Gemini CLI (user level)
itu skills install --target claude         # ~/.claude/skills/itu-sdk
itu skills install --target codex          # ~/.agents/skills/itu-sdk
itu skills install --target gemini         # ~/.gemini/skills/itu-sdk
itu skills install --project               # into the current project instead
itu skills install --target ./some/folder  # anywhere else
itu skills path                            # where the bundled skill is
```

- **Claude Code**: picked up from `~/.claude/skills`. **Claude.ai / Claude Desktop**: zip the folder from `itu skills path` and upload it under Settings → Capabilities → Skills (the agent needs a shell with `itu` installed to run it).
- **OpenAI Codex**: picked up from `~/.agents/skills`.
- **Gemini CLI**: picked up from `~/.gemini/skills` (skills may need enabling in its settings).
- **Your own agent loop**: put `SKILL.md` in the system prompt and give the model a shell tool, or call the Python SDK
  directly; `itu list --json` is a machine-readable catalog of every method and parameter.

## Development

```bash
python -m venv .venv && .venv/Scripts/activate      # source .venv/bin/activate on macOS/Linux
pip install -e ".[dev]"
pytest
python scripts/gen_skills.py                        # after adding or changing a method
```

Adding a method: write it on the site client and tag it with `@endpoint("Group name")`
(`write=True` if it changes data). It then appears in `itu list`, the explorer and the skill references.
Adding a site: subclass `SiteClient` (see `src/itu_sdk/sites/`), add it to `SITES` in `client.py` and `SERVICES` in `registry.py`.

### Releasing

Releases go to PyPI from GitHub Actions ([publish.yml](https://github.com/AtaTrkgl/itu-sdk/blob/main/.github/workflows/publish.yml)) with
[Trusted Publishing](https://docs.pypi.org/trusted-publishers/), so no API token is stored anywhere.

1. Bump `__version__` in `src/itu_sdk/__init__.py` and commit.
2. Create a GitHub release with tag `v<version>` (e.g. `v0.3.0`). The workflow tests, builds and uploads to PyPI.
3. For a dry run, start the **Publish** workflow manually: it uploads to TestPyPI instead.

Reverse-engineering notes are in [docs/](https://github.com/AtaTrkgl/itu-sdk/tree/main/docs): the login flow, the Kepler endpoint catalog and the Ninova page map.

## License

MIT
