# AI Slop & Grammar Rules (English & Vietnamese)

This document lists the AI-slop and writing-quality rules checked by `@CanhSatChinhTa` (powered by `gemini-4-hydrogen`). Contributors can update this file to add new banned phrases, calques, or replacement patterns.

> **Contributor note:** Keep `docs/ai-slop-rules.md` and `actions/run-gemini-review/ai-slop-rules.md` synchronized (verified by `tests/test_run_gemini_review.py`). Repositories using `pr-summary.yml@v1` can also override these rules locally at `.github/ai-slop-rules.md`.

---

## Part 1: English AI-Slop & Grammar Rules (`P1`-`P10`)

### `P1` Inflated and Marketing Words
Replace vague praise with the exact mechanism, number, or measured property.

| Flagged Terms | Replace With |
| :--- | :--- |
| `comprehensive`, `holistic`, `end-to-end` | List what is actually covered |
| `robust`, `powerful`, `groundbreaking`, `cutting-edge`, `state-of-the-art` | Measured property or delete |
| `seamless`, `effortless`, `easily`, `quickly` | Step count, latency, or delete |
| `optimal`, `efficient` | Exact metric or comparison |
| `pivotal`, `crucial`, `key`, `cornerstone`, `vital role` | Concrete impact or reason |
| `nuanced`, `multifaceted`, `in-depth`, `deep dive` | Specific detail examined |
| `delve`, `tapestry`, `landscape`, `realm`, `testament`, `leverage`, `harness`, `showcase`, `foster`, `navigate`, `underscore`, `streamline`, `synergy`, `game-changer`, `unlock`, `empower`, `elevate` | Plain verb describing the real action |
| `extremely`, `truly`, `absolutely`, `incredibly` | Delete |

### `P2` Overclaims
Flag `always`, `every`, `any time`, `guarantees`, `precisely`, `pinpoints exactly`, `100%` unless the diff proves the claim across all code paths. State observed scope instead.

### `P3` Throat-Clearing and Meta-Commentary
Delete openers that announce instead of stating content, including `It is important to note`, `It is worth mentioning`, `In today's ...`, `In the context of ...`, `Let's dive into`, `This section will ...`, `In conclusion`, `Overall`, `In other words`.

### `P4` Empty Purpose Framing
Rewrite `helps you ...`, `allows you to ...`, `enables you to ...`, `designed to ...`, `empowers you` with the tool or function as subject and a concrete verb.

### `P5` Formula Constructions
Avoid `not only ... but also ...` for empty emphasis, `it's not X, it's Y`, question-style headings (`Why does this matter?`), genre-prefixed titles (`Overview: ...`), and `Whether you're a beginner or an expert`.

### `P6` Structure on Autopilot
Avoid forced three-item lists, bulleting connected prose, more than two bold spans per sentence/item, mirror sections with repetitive closing tips, and repeated disclaimers.

### `P7` Punctuation Tics
Do not use em dashes, spaced en dashes, ellipses, exclamation marks, or `->` arrows in prose. Avoid colons and semicolons in regular prose (colons inside code identifiers, URLs, or `path:line` references are fine).

### `P8`-`P10` Glossing, Filler, and Code/Data Drift
- **`P8` Glossing:** Define a term once; avoid repeating parenthetical synonyms.
- **`P9` Obvious filler:** Delete empty instructions such as `Please read carefully`.
- **`P10` Code/data mismatch:** Flag any claim, symbol name, count, or threshold that disagrees with the diff.
- **English Grammar:** Check subject-verb agreement, articles (`a`/`an`/`the`), tense consistency, singular/plural nouns, and spelling typos.

---

## Part 2: Vietnamese AI-Slop & Grammar Rules (`V1`-`V8`)

### `V1` Từ ngữ sáo rỗng và phóng đại kiểu dịch từ tiếng Anh
Thay từ ca ngợi chung chung bằng cơ chế, con số hoặc điều kiện cụ thể trong mã/tài liệu.

| Cụm từ cần tránh | Cách sửa gợi ý |
| :--- | :--- |
| `toàn diện`, `chuyên sâu`, `đa chiều`, `tối tân`, `đột phá`, `tiên tiến`, `vượt trội` | Nêu rõ phạm vi xử lý hoặc thông số đo được |
| `mạnh mẽ`, `liền mạch`, `mượt mà`, `tối ưu hóa` (không có số liệu) | Nêu rõ hành vi hoặc mức cải thiện đo được |
| `then chốt`, `cốt lõi`, `đóng vai trò quan trọng`, `bước ngoặt`, `nền tảng` | Nêu thẳng lý do hoặc tác động kỹ thuật |
| `tận dụng tối đa`, `khai phá`, `nâng tầm`, `thúc đẩy`, `mở khóa`, `trao quyền` | Dùng động từ mô tả trực tiếp thao tác (`dùng`, `gọi`, `tách`, `kiểm tra`) |
| `bức tranh toàn cảnh`, `hệ sinh thái`, `hành trình`, `tinh chỉnh sâu sắc` | Xóa hoặc thay bằng tên module/quy trình cụ thể |

### `V2` Khẳng định quá mức
Tránh `luôn luôn`, `mọi trường hợp`, `đảm bảo 100%`, `chính xác tuyệt đối`, `hoàn hảo`, `không thể lỗi` trừ khi mã nguồn chứng minh được mọi nhánh. Nêu rõ phạm vi đã kiểm tra.

### `V3` Câu rào đón, mở đầu sáo rỗng
Xóa các cụm mở đầu thừa như `Điều quan trọng cần lưu ý là`, `Đáng chú ý là`, `Trong bối cảnh hiện nay`, `Trong kỷ nguyên AI`, `Hãy cùng tìm hiểu`, `Hãy cùng đi sâu vào`, `Phần này sẽ trình bày`, `Tóm lại`, `Nhìn chung`, `Nói cách khác`.

### `V4` Khung câu rỗng kiểu "giúp bạn..."
Tránh `giúp bạn dễ dàng...`, `cho phép bạn...`, `được thiết kế để...`, `mang lại trải nghiệm...`. Đặt tên hàm, script hoặc tài liệu làm chủ ngữ và dùng động từ cụ thể.

### `V5` Cấu trúc câu rập khuôn
Tránh `không chỉ ... mà còn ...` (khi chỉ dùng để nhấn mạnh sáo), `đây không phải là X, mà là Y`, tiêu đề dạng câu hỏi tự trả lời (`Tại sao điều này quan trọng?`), và liệt kê 3 tính từ ghép nhịp (`nhanh chóng, hiệu quả và an toàn`).

### `V6` Lạm dụng định dạng và dấu câu
Không dùng gạch nối dài, dấu chấm than, dấu ba chấm trong văn bản kỹ thuật; không in đậm quá 2 cụm từ trong một câu; không dùng mũi tên trong văn xuôi; không chẻ một đoạn giải thích ngắn thành các gạch đầu dòng rời rạc.

### `V7` Dịch cứng và chú thích song ngữ dư thừa
Không lặp lại chú thích mở ngoặc cho các thuật ngữ đã quen hoặc đã định nghĩa trước đó (`học liên tục (Continual Learning)`, `mô hình (model)`, `dữ liệu (data)`). Giữ nguyên thuật ngữ chuyên ngành phổ biến (PR, diff, token, PyTorch, GitHub Actions) hoặc giải thích đúng một lần ở chỗ xuất hiện đầu tiên. Tránh đại từ sáo như `bạn đọc thân mến`, `chúng ta hãy cùng nhau`.

### `V8` Chính tả, dấu thanh và ngữ pháp tiếng Việt
Kiểm tra các lỗi tiếng Việt sau trong tài liệu, bình luận mã, chuỗi giao diện và nội dung PR:
- Sai hoặc thiếu dấu thanh, nhầm dấu hỏi/ngã, sai quy tắc đặt dấu thanh (`hòa` vs `hoà` không thống nhất trong cùng tài liệu).
- Lỗi chính tả thường gặp (`sử lý` -> `xử lý`, `sát nhập` -> `sáp nhập`, `chuẩn đoán` -> `chẩn đoán`, `dành` vs `giành`, `truy suất` -> `truy xuất`).
- Câu bị động dịch nguyên văn từ tiếng Anh (`được sử dụng để được chạy bởi...`), câu thiếu chủ ngữ/vị ngữ, viết tắt tùy tiện (`ko`, `dc`, `mn`), hoặc dư khoảng trắng trước dấu câu.
