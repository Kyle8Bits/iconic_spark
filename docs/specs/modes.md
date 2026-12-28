# Spec: hai công tắc `mode` và `auth`

Cách dùng: [`../MODES.md`](../MODES.md). File này ghi hệ thống **phải** hoạt động thế nào; sửa script thì sửa cả ở đây.

## 1. Mục tiêu

- Một project đổi được nguồn việc (`mode`) và cách gọi model (`auth`) nhiều lần, mỗi lần một lệnh.
- Hai công tắc không phụ thuộc nhau: không lệnh nào đọc giá trị của công tắc kia để quyết định.
- Đổi đi rồi đổi về thì cấu hình và phần flow sửa tay trở lại như trước.

Ngoài phạm vi: chạy hai mode cùng lúc cho một project; chuyển việc đang dở từ wiki sang Plane hoặc ngược lại;
đổi model hay tài khoản của phiên điều phối.

## 2. Nơi lưu

| | `mode` | `auth` |
|---|---|---|
| Biến | `AIWF_MODE` | `AIWF_AUTH` |
| Giá trị đang chạy | `~/.config/ai-workflow/projects/<slug>.creds` | file đó, rồi `~/.config/ai-workflow/credentials` |
| Không có thì là | `sky-team` | `litellm` |
| Ai đọc | wrapper của watcher, `check_prereqs.sh`, `switch.py` | `run_worker.sh`, `check_prereqs.sh`, `switch.py` |
| Ghi thêm ở | `"mode"` trong profile, flow skill | không |

- Biến môi trường cùng tên thắng file.
- `"mode"` trong profile là giá trị lúc dựng. Lệch với `AIWF_MODE` thì scaffold dừng và chỉ sang `switch.py`.
- Điều phối gọi `run_worker.sh` với `--creds` của project, nếu không thì lựa chọn riêng của project không được đọc.
- `run_worker.sh` còn nhận `keychain:<service>` và `env`; `switch.py` không đặt hai giá trị này.

## 3. Bốn tổ hợp

| | `litellm` | `subscription` |
|---|---|---|
| `sky-team` | wiki/Slack, agent qua gateway (bản gốc) | wiki/Slack, agent dùng gói Claude |
| `pilot` | Plane, agent qua gateway | Plane, agent dùng gói Claude |

## 4. Đổi mode

Điều kiện, sai một điều là thoát mã 1 và không đổi gì:

1. Profile có nguồn của mode đích. `pilot` còn cần nhánh UAT khác nhánh production.
2. Wrapper watcher của mode đích đã có. `pilot` còn cần `./board`, và `./board check` phải đạt.
3. Tìm được phần flow hiện tại trong flow skill: từ tiêu đề đầu tiên của nó tới `## Project rules`.
4. Sang `sky-team` mà không có `--keep-pending`: `--init` của các watcher wiki / Slack chạy được. Bước này ghi
   trạng thái "đã xem" của watcher, và là thứ duy nhất có thể đã đổi nếu watcher sau nó báo lỗi.

Sau đó, theo thứ tự:

1. Cất phần flow hiện tại vào `flow.<mode cũ>.md`.
2. Thay phần flow bằng `flow.<mode mới>.md` nếu có, không thì từ mẫu. Cập nhật dòng Mode, Sources và các tiền tố trong mô tả.
3. Ghi `"mode"` vào profile.
4. Ghi `AIWF_MODE`. Dòng này ghi cuối vì nó là thứ bật watcher mới và tắt watcher cũ.

Watcher của cả hai mode luôn nằm trong cron. Wrapper so `AIWF_MODE` với mode của mình, khác thì thoát 0 và không in gì.
Nhờ vậy đổi mode không đụng cron, và không lúc nào hai nguồn cùng giao việc.

## 5. Đổi auth

1. `subscription`: `claude auth status` phải đạt. `litellm`: đủ bốn khóa `AIWF_LITELLM_*`, `AIWF_*_MODEL`. Chỉ kiểm tra khóa có giá trị,
   không in giá trị và không gọi thử gateway.
2. Ghi `AIWF_AUTH` vào creds của project. Không dòng nào khác đổi, quyền file giữ 600.
3. Áp dụng từ agent tiếp theo.

## 6. Mode `pilot`

Một workspace Plane dùng chung, mỗi repo code một project. Nhánh `uat` = Done + UAT, nhánh `main` = Done.

| Từ | Sang | Ai |
|---|---|---|
| Backlog | Todo | người |
| Todo | In Queue | watcher |
| In Queue | In Progress, Escalation | điều phối |
| In Progress | PR, Escalation | điều phối |
| PR | UAT, In Progress, Escalation | điều phối |
| UAT | Done, In Progress, Escalation | điều phối |
| Escalation | In Progress | điều phối (khi được trả lời ngay trong phiên) |
| bất kỳ | Todo, Backlog, Cancel | người |

- `./board move` từ chối mọi bước khác. Escalation cần câu hỏi. Done cần bản duyệt `approved` có ghi đúng mã card.
  Đây là rào chắn trong script; người có token vẫn kéo được trên Plane.
- Cột `Cancelled` / `Canceled` có sẵn của Plane được dùng làm Cancel.
- Watcher giao một card mỗi lần, khi không có card nào ở In Progress hoặc PR. Thứ tự: ưu tiên, rồi card cũ hơn.
- Card đã giao mà vẫn ở In Queue sau 30 phút thì giao lại và báo. Bị kéo về Todo thì giao lại ngay khi tới lượt.
- Card đang làm bị Cancel, kéo về Backlog hoặc xoá thì điều phối được báo dừng trước khi nhận card khác.
- Phiên điều phối chưa sẵn sàng: báo một lần, giữ nguyên card và thử lại ở lượt sau.
- Lên PROD là cả cột UAT. Card lỗi phải revert khỏi `uat` trước.

## 7. Kiểm chứng

| Yêu cầu | Test |
|---|---|
| 4 tổ hợp, đổi cái này không đổi cái kia | `test_setup.py` `test_switches_are_independent` |
| Đổi đi đổi về giữ phần sửa tay, chỉ một nguồn chạy | `test_mode_there_and_back_keeps_edits` |
| Chưa sẵn sàng thì không đổi gì | `test_not_ready_changes_nothing` |
| Scaffold không đè mode đang chạy | `test_scaffold_refuses_a_hand_edited_mode` |
| Mục 6 | `test_plane.py` |
