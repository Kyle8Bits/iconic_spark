# Đổi mode và đổi cách gọi model

Mỗi project có **hai công tắc độc lập**. Đổi cái này không ảnh hưởng cái kia, cả 4 tổ hợp đều chạy được.

| Công tắc | Trả lời câu hỏi | Giá trị | Mặc định |
|---|---|---|---|
| **mode** | Việc đến từ đâu? | `sky-team`: wiki, Slack · `pilot`: board Plane | `sky-team` |
| **auth** | Agent gọi model bằng gì? | `litellm`: API qua gateway · `subscription`: gói Claude của máy | `litellm` |

Quy tắc chi tiết và lý do: [`specs/modes.md`](specs/modes.md).

## Lệnh

```bash
cd ~/work/iconic_spark/.claude/skills/ai-workflow-setup/scripts

python3 switch.py --profile <slug>                       # xem cả hai đang ở đâu
python3 switch.py --profile <slug> --mode pilot          # sang Plane
python3 switch.py --profile <slug> --mode sky-team       # về wiki / Slack
python3 switch.py --profile <slug> --auth subscription   # sang gói Claude
python3 switch.py --profile <slug> --auth litellm        # về API
```

Lệnh kiểm tra bên đích trước. Nếu thiếu gì, nó nói rõ thiếu gì và **không đổi gì cả**.

## Đổi mode

**Chuẩn bị, chỉ một lần cho mỗi project:**

1. Khai cả hai nguồn trong profile `<slug>.json`. `"mode"` chọn nguồn đang chạy, nguồn kia nằm chờ:
   ```json
   "mode": "sky-team",
   "branches": {"integration": "uat", "production": "main"},
   "sources": {
     "wiki": {"collection": "<id>", "authors": ["<BA>"], "every": "10m"},
     "slack": null,
     "plane": {"workspace": "<slug workspace>", "project": "WID", "every": "2m"}
   }
   ```
2. Chạy `python3 scaffold_project.py --profile <slug>`. File đã có được giữ nguyên, chỉ thêm phần thiếu.
3. Có Plane thì chạy `./board setup --name "<tên>"` trong workdir, xem danh sách, rồi thêm `--apply` để tạo.
4. Đăng ký **cả hai** watcher vào cron theo lệnh mà bước 2 in ra. Sau này không phải sửa cron nữa.

**Mỗi lần đổi:**

1. Để việc đang làm chạy xong, hoặc dừng nó. Lệnh đổi mode không dừng agent và không chuyển việc sang nguồn mới.
2. Chạy `switch.py --profile <slug> --mode ...`.
3. Nhắn phiên điều phối đọc lại flow skill (lệnh in sẵn câu cần nhắn).

| Khi đổi sang | Điều cần biết |
|---|---|
| `pilot` | Card đang ở Todo được nhận ngay ở lượt quét đầu. Dọn cột Todo trước nếu chưa muốn chạy. |
| `sky-team` | Thay đổi trên wiki / Slack trong lúc ở `pilot` được coi là đã xem. Muốn nhận cả chúng thì thêm `--keep-pending`. Card còn trên Plane nằm yên đó. |

Phần flow bạn tự sửa trong skill không mất: mỗi mode có bản riêng (`flow.<mode>.md`), đổi về là có lại.

## Đổi auth

| Khi đổi sang | Cần có |
|---|---|
| `subscription` | Đã chạy `claude auth login` trên máy chạy agent |
| `litellm` | `AIWF_LITELLM_URL`, `AIWF_LITELLM_KEY`, `AIWF_OPUS_MODEL`, `AIWF_SONNET_MODEL` trong file credentials |

- Có hiệu lực từ agent **khởi động tiếp theo**. Agent đang chạy giữ cách cũ.
- Phiên điều phối luôn dùng đăng nhập Claude của máy, không theo công tắc này.
- Với `subscription`, agent và điều phối dùng chung hạn mức. Hết hạn mức thì cả hai cùng dừng.
- Đặt mặc định cho mọi project: ghi `AIWF_AUTH=...` vào `~/.config/ai-workflow/credentials`. Project nào đã chọn riêng thì vẫn theo lựa chọn riêng.
- Chỉ đổi cho một agent: `run_worker.sh --auth ...`.

## Xử lý lỗi

| Hiện tượng | Cách làm |
|---|---|
| `not ready, missing: ...` | Chạy lại `scaffold_project.py --profile <slug>` rồi làm các lệnh nó in ra |
| `not ready, the Plane board` | `./board setup` để xem thiếu cột / label nào, rồi `--apply` |
| `not ready: cannot find the ... flow` | Tiêu đề đầu của phần flow, hoặc `## Project rules`, trong flow skill đã bị đổi. Sửa lại đúng tên |
| scaffold báo `runs in mode X but the profile says Y` | `"mode"` trong profile bị sửa tay. Đổi bằng `switch.py` |
| Đổi rồi mà watcher không nhận việc | `switch.py --profile <slug>` xem mode, rồi `hermes cron list` xem job của mode đó đã đăng ký chưa |
| Đổi auth mà không ăn | Dòng `auth:` ghi `(environment)` nghĩa là biến `AIWF_AUTH` trong shell đang thắng: `unset AIWF_AUTH` |
