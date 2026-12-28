# iconic_spark · AI agent pipeline

[![ci](https://github.com/Kyle8Bits/iconic_spark/actions/workflows/ci.yml/badge.svg)](https://github.com/Kyle8Bits/iconic_spark/actions/workflows/ci.yml)

Quy trình làm việc với AI agent: nhận yêu cầu từ BA, agent code / test / review, CI/CD, duyệt và deploy.
Repo gồm sơ đồ, một profile mẫu và bộ **skill có script**. Chưa có project nào được đăng ký. Với bộ này, **AI tự dựng workflow cho một project mới**;
người chỉ nhập key, cấp quyền và duyệt.

## Giao cho AI tự setup

Mở Claude Code trên máy chạy agent (trong tmux) rồi dán prompt:

```
Setup AI workflow cho project <tên> (repo <org/repo>), mode <sky-team / pilot>, nguồn việc <wiki / Slack / Plane>.
Làm theo docs/AI-SETUP.md trong repo Kyle8Bits/iconic_spark.
```

AI tự clone kit, chạy `scripts/bootstrap.sh` (cài skill và kiểm tra máy), đọc repo đích để viết profile
(`detect_repo.py`), scaffold, đăng ký watcher, mở phiên, kiểm tra rồi chạy thử một yêu cầu đến UAT.
Chi tiết ở [`docs/AI-SETUP.md`](docs/AI-SETUP.md).

| AI làm | Người làm |
|---|---|
| clone, cài skill, kiểm tra máy | nhập giá trị key (prompt ẩn của keychain hoặc editor), AI không bao giờ thấy |
| đọc repo đích → viết profile (CI, test, Node, deploy, DB, nhánh) | tạo token trên các site (Slack app, Outline, Render, Vercel, Google SA, key LiteLLM từ admin) |
| scaffold thư mục, flow skill, creds file (chỉ có tên key), cron, tmux | cấp quyền: org GitHub, collection wiki, mời bot vào kênh |
| kiểm tra (`kb_audit`, `check_prereqs`, tin nhắn test) | việc admin máy một lần: auto-login, tự bật lại sau mất điện |
| chạy thử một yêu cầu đến UAT, báo cáo | trả lời câu hỏi nghiệp vụ, **duyệt mọi lần lên PROD** |

## Hai mode

| Mode | Nguồn việc | Theo dõi ở |
|---|---|---|
| `sky-team` (mặc định, bản gốc) | trang và comment trên wiki, Slack | trang kết quả trên wiki, Telegram / Slack |
| `pilot` | card trên Plane được người kéo vào **Todo** | cột và comment của card |

Mode `pilot`: `Backlog → Todo → In Queue → In Progress → PR → UAT → Done`, thêm `Escalation` (chờ người trả
lời) và `Cancel`. Watcher đưa card từ Todo vào hàng đợi và giao từng card một; phiên điều phối kéo card qua
các cột còn lại. Nhánh `uat` = Done + UAT, nhánh `main` = Done. Mỗi repo code là một project trong cùng một
workspace. Chọn mode bằng `"mode"` trong profile.

Cách agent gọi model (`litellm` = API, `subscription` = gói Claude) là một công tắc **riêng**, không phụ thuộc mode.
Đổi qua lại bằng `switch.py`: hướng dẫn ở [`docs/MODES.md`](docs/MODES.md), quy tắc ở
[`docs/specs/modes.md`](docs/specs/modes.md). Sơ đồ bên dưới vẽ mode `sky-team`.

## Sơ đồ

**1. Tổng quan theo zone** (tô cam = thành phần chính, trắng = phụ trợ không thể thiếu)

![Tổng quan](docs/diagrams/agent-workflow-01-overview.png)

**2. Một yêu cầu từ đầu đến cuối** (làn = vai trò, thời gian chạy từ trên xuống)

![Luồng chi tiết](docs/diagrams/agent-workflow-02-flow.png)

## Project

Chưa có project nào. Profile mẫu `example.json` (sky-team) và `example-pilot.json` nằm ở
`.claude/skills/ai-workflow-setup/assets/profiles/`; mỗi project mới thêm một file
`<slug>.json` cạnh đó (xem [`docs/AI-SETUP.md`](docs/AI-SETUP.md)).

## Key theo thành phần

Cách lấy từng key, từng bước: [`keys-and-access.md`](.claude/skills/ai-workflow-setup/references/keys-and-access.md).

| Thành phần | Key | Lưu ở |
|---|---|---|
| Điều phối (push, PR, merge) | GitHub login: `repo`, `workflow`, `read:org` | `gh auth login` |
| Watcher wiki + trang kết quả | `OUTLINE_URL`, `OUTLINE_API_KEY` | credentials dùng chung |
| Watcher Slack + trả lời | `SLACK_BOT_TOKEN` (bot được mời vào kênh) | credentials dùng chung |
| Duyệt bằng reaction trên DM | `SLACK_USER_TOKEN` (`reactions:read`) | creds của project |
| Notifier | `SLACK_NOTIFY_CHANNEL` · bot Telegram (Hermes) | creds của project · cấu hình Hermes |
| Claude agent | `AIWF_LITELLM_URL`, `AIWF_OPUS_MODEL`, `AIWF_SONNET_MODEL` · `AIWF_LITELLM_KEY` (mỗi project một key) | dùng chung · creds của project |
| Claude agent, không dùng LiteLLM | `AIWF_AUTH=subscription` (dùng đăng nhập Claude của máy, chung hạn mức với phiên điều phối) | dùng chung hoặc creds của project |
| Deploy Render / Vercel | `render-api-key` · `vercel-token` | keychain |
| QA trên UAT | `<slug>-uat-<role>` (chỉ tài khoản seed/test) | keychain |
| Tài liệu Drive | `<SLUG>_DRIVE_SA_FILE` (đường dẫn file service account) | creds của project |
| Watcher Plane + `./board` (mode pilot) | `PLANE_API_TOKEN` | credentials dùng chung hoặc keychain `plane-api-token` |
| Secret của app (DB, JWT, Supabase…) | không đặt trên máy agent | biến môi trường của Render / Vercel |

## Skills (`.claude/skills/`)

| Skill | Dùng khi | Script chính |
|---|---|---|
| `ai-workflow-setup` | dựng workflow cho project mới (**bắt đầu ở đây**) | `check_prereqs.sh`, `detect_repo.py`, `scaffold_project.py`, `switch.py`, profile mẫu `example`, `example-pilot` |
| `agent-workers` | giao việc cho 1–2 Claude agent headless | `run_worker.sh` (LiteLLM, subscription hoặc OAuth), `wait_workers.sh` |
| `request-watcher` | tự bắt việc từ wiki / Slack / Plane, gõ prompt vào tmux | `outline_watch.py`, `slack_watch.py`, `plane_watch.py`, `plane_board.py`, `tmux_prompt.py` |
| `notify-approve` | báo cáo, alert, xin duyệt bằng reaction ✅/❌ | `notify.py`, `ask_approval.py`, `check_approvals.py` |
| `session-recovery` | reboot xong tự dựng lại tmux + Claude Code | `sessions_up.sh`, `install_launchagent.sh` |
| `common-skills` | skill nào dùng chung, sync xuống host/project không đè sửa local | `sync_skills.py`, `references/catalog.md` |
| `knowledge-base` | các tầng context, audit thiếu sót / lộ secret, tìm lại session cũ | `kb_audit.py`, `kb_search.py`, `context_sync.sh` |

Tài liệu tham khảo trong `ai-workflow-setup/references/`: `project-examples.md`, `keys-and-access.md`,
`tools-and-mcp.md`, `components.md`.

Repo không chứa secret nào, chỉ có tên key và nơi lưu.

## Test

```bash
python3 -m unittest discover -s tests
```

70 test, chỉ dùng thư viện chuẩn, chạy khoảng 100 giây. Mỗi test chạy trong một thư mục tạm, với HOME giả,
tmux server riêng và API Slack/Outline/Plane/Telegram giả, nên không đụng tới phiên đang chạy hay key thật.
CI chạy lại cả bộ, cộng shellcheck, trên Linux và macOS ở mọi PR. Chi tiết: [`tests/README.md`](tests/README.md).

## Sửa sơ đồ

Mỗi sơ đồ trong `docs/diagrams/` có `.excalidraw` (mở trên excalidraw.com để sửa), `.svg` và `.png`.
