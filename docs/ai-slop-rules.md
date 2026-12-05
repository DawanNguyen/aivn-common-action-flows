# AI Slop & Grammar Rules (English & Vietnamese)

This document lists the AI-slop and writing-quality rules checked by `@CanhSatChinhTa` (powered by `gemini-4-hydrogen`). Contributors can update this file to add new banned phrases, calques, or replacement patterns.

> **Contributor note:** Keep `docs/ai-slop-rules.md` and `actions/run-gemini-review/ai-slop-rules.md` synchronized (verified by `tests/test_run_gemini_review.py`). Repositories using `pr-summary.yml@v1` can also override these rules locally at `.github/ai-slop-rules.md`.

---

## Part 1: English AI-Slop & Grammar Rules (`P0`-`P10`)

A single flagged word is a weak sign. Keep it when it is the most precise word, a term the text defines, or a correct technical use.

### `P0` Leftover Chat Text and Placeholders
Report these first.
- Chat text left in a document, such as `I hope this helps` or `Would you like me to`.
- Knowledge-cutoff statements, such as `As of my last knowledge update`.
- Unfilled placeholders, such as `[insert name]`, `[citation needed]`, `20XX`. Code placeholders such as `{task}` and template fields meant to be filled in later are not leftovers.
- Chat tool markup, such as `oaicite`, `contentReference`, or `utm_source` in links.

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
| `boasts`, `garner`, `interplay`, `meticulous`, `bolster`, `enduring`, `vibrant` | The plain verb or the fact |
| `stands as`, `setting the stage`, `pave the way`, `underscores its importance`, `evolving landscape` (inflated significance) | What happened or what follows from it |
| `serves as`, `boasts`, `features` (avoiding `is` and `has`) | `is` or `has` |
| `quietly`, `this matters` | Keep only when it adds a fact |

Do not flag correct technical uses, such as `end-to-end training`, `loss landscape`, `surgical navigation`, `leverage points`, `robust to label noise`, `robust estimator`, `key` as in an API or dictionary key, or `features` as model inputs or product features.

### `P2` Overclaims
Flag `always`, `every`, `any time`, `guarantees`, `precisely`, `pinpoints exactly`, `100%` unless the diff proves the claim across all code paths. State observed scope instead.

Flag unnamed authority, such as `Experts argue` or `Studies show` with no citation in the same sentence. Ask for a named source or drop the claim.

### `P3` Throat-Clearing and Meta-Commentary
Delete openers that announce instead of stating content, including `It is important to note`, `It is worth mentioning`, `In today's ...`, `In the context of ...`, `Let's dive into`, `This section will ...`, `In conclusion`, `Overall`, `In other words`.

### `P4` Empty Purpose Framing
Rewrite `helps you ...`, `allows you to ...`, `enables you to ...`, `designed to ...`, `empowers you` with the tool or function as subject and a concrete verb.

### `P5` Formula Constructions
Avoid `not only ... but also ...` for empty emphasis, `it's not X, it's Y`, question-style headings (`Why does this matter?`), genre-prefixed titles (`Overview: ...`), and `Whether you're a beginner or an expert`.

Also flag these.
- Other negative contrasts used for emphasis, such as `not just X, but Y`, `this isn't merely X. It's Y`, and `No X. No Y. Just Z.` A contrast that corrects a real misreading stays.
- A trailing `-ing` comment, such as `, highlighting its potential` or `, ensuring reliability`, unless the diff or data show it.
- Challenges-then-hope endings, such as `Despite these challenges, the future remains promising`. Name the open problem or stop.

### `P6` Structure on Autopilot
Avoid forced three-item lists, bulleting connected prose, more than two bold spans per sentence/item, mirror sections with repetitive closing tips, and repeated disclaimers.

### `P7` Punctuation Tics
Do not use em dashes, spaced en dashes, ellipses, exclamation marks, or `->` arrows in prose.

**Semicolons and colons.** Document text contains no `;` or `:`. This covers prose, headings, lists, tables and lead-ins, in English and Vietnamese.
- Report each as category `Warning (punctuation)`. It is advice and never a blocking error. One row per file may group them.
- Exempt are code blocks, inline code, math, URLs, DOIs, HTML and other markup, YAML frontmatter, syntax that needs the character (such as `path:line`), and formats the repository requires (such as a `feat:` commit or PR title prefix).
- In a quotation or a published title, flag it and ask the author. Never propose a changed quotation or title.
- Rewrite with two sentences, a conjunction, or a table. A suggested fix must not add `;` or `:`.

### `P8`-`P10` Glossing, Filler, and Code/Data Drift
- **`P8` Glossing:** Define a term once; avoid repeating parenthetical synonyms.
- **`P9` Obvious filler:** Delete empty instructions such as `Please read carefully`.
- **`P10` Code/data mismatch:** Flag any claim, symbol name, count, or threshold that disagrees with the diff.
- **Citations.** This check does not verify that references or DOIs exist. When a changed claim depends on one, say it needs a citation check (the `check-references` step of `validate-latex`, or the `citation-management` skill).
- **English Grammar:** Check subject-verb agreement, articles (`a`/`an`/`the`), tense consistency, singular/plural nouns, and spelling typos.

---

## Part 2: Vietnamese AI-Slop & Grammar Rules (`V1`-`V8`)

A suggested fix for Vietnamese text stays in Vietnamese, in the register of the original. The AI-slop phrases below rest on blogs and community posts, with no academic study found, so treat each one as a weak sign for the reader's judgment.

### `V1` Từ ngữ sáo rỗng và phóng đại kiểu dịch từ tiếng Anh
Thay từ ca ngợi chung chung bằng cơ chế, con số hoặc điều kiện cụ thể trong mã/tài liệu.

| Cụm từ cần tránh | Cách sửa gợi ý |
| :--- | :--- |
| `toàn diện`, `chuyên sâu`, `đa chiều`, `tối tân`, `đột phá`, `tiên tiến`, `vượt trội` | Nêu rõ phạm vi xử lý hoặc thông số đo được |
| `mạnh mẽ`, `liền mạch`, `mượt mà`, `tối ưu hóa` (không có số liệu) | Nêu rõ hành vi hoặc mức cải thiện đo được |
| `then chốt`, `cốt lõi`, `đóng vai trò quan trọng`, `bước ngoặt`, `nền tảng` | Nêu thẳng lý do hoặc tác động kỹ thuật |
| `tận dụng tối đa`, `khai phá`, `nâng tầm`, `thúc đẩy`, `mở khóa`, `trao quyền` | Dùng động từ mô tả trực tiếp thao tác (`dùng`, `gọi`, `tách`, `kiểm tra`) |
| `bức tranh toàn cảnh`, `hệ sinh thái`, `hành trình`, `tinh chỉnh sâu sắc` | Xóa hoặc thay bằng tên module/quy trình cụ thể |

| `minh chứng cho`, `bức tranh tổng thể`, `khám phá sâu` | Nêu bằng chứng, phạm vi hoặc nội dung cụ thể |

### `V2` Khẳng định quá mức
Tránh `luôn luôn`, `mọi trường hợp`, `đảm bảo 100%`, `chính xác tuyệt đối`, `hoàn hảo`, `không thể lỗi` trừ khi mã nguồn chứng minh được mọi nhánh. Nêu rõ phạm vi đã kiểm tra.

### `V3` Câu rào đón, mở đầu sáo rỗng
Xóa các cụm mở đầu thừa như `Điều quan trọng cần lưu ý là`, `Đáng chú ý là`, `Trong bối cảnh hiện nay`, `Trong kỷ nguyên AI`, `Hãy cùng tìm hiểu`, `Hãy cùng đi sâu vào`, `Phần này sẽ trình bày`, `Tóm lại`, `Nhìn chung`, `Nói cách khác`, `Trong bối cảnh ... đang phát triển không ngừng`, `Trong phần này chúng ta sẽ`, `Như đã đề cập ở trên`, `Dưới đây là`.

Xem xét thêm việc lặp `Hơn nữa`, `Thêm vào đó` và các câu kết như `Kết luận là`, `tương lai đầy hứa hẹn`. Chỉ ra câu đúng nhưng rỗng, ý bị lặp, đoạn không có ví dụ hay con số thật.

### `V4` Khung câu rỗng kiểu "giúp bạn..."
Tránh `giúp bạn dễ dàng...`, `cho phép bạn...`, `được thiết kế để...`, `mang lại trải nghiệm...`. Đặt tên hàm, script hoặc tài liệu làm chủ ngữ và dùng động từ cụ thể.

### `V5` Cấu trúc câu rập khuôn
Tránh `không chỉ ... mà còn ...` (khi chỉ dùng để nhấn mạnh sáo), `đây không phải là X, mà là Y`, tiêu đề dạng câu hỏi tự trả lời (`Tại sao điều này quan trọng?`), và liệt kê 3 tính từ ghép nhịp (`nhanh chóng, hiệu quả và an toàn`).

Tránh cả `không đơn thuần là ..., mà là ...` và `tưởng chừng ... nhưng ...` khi chỉ để tạo kịch tính.

### `V6` Lạm dụng định dạng và dấu câu
Không dùng gạch nối dài, dấu chấm than, dấu ba chấm trong văn bản kỹ thuật; không in đậm quá 2 cụm từ trong một câu; không dùng mũi tên trong văn xuôi; không chẻ một đoạn giải thích ngắn thành các gạch đầu dòng rời rạc.

Dấu `;` và `:` trong văn bản tiếng Việt áp dụng đúng quy tắc, ngoại lệ và mức `Warning (punctuation)` ở `P7`.

### `V7` Dịch cứng và chú thích song ngữ dư thừa
Không lặp lại chú thích mở ngoặc cho các thuật ngữ đã quen hoặc đã định nghĩa trước đó (`học liên tục (Continual Learning)`, `mô hình (model)`, `dữ liệu (data)`). Giữ nguyên thuật ngữ chuyên ngành phổ biến (PR, diff, token, PyTorch, GitHub Actions) hoặc giải thích đúng một lần ở chỗ xuất hiện đầu tiên. Tránh đại từ sáo như `bạn đọc thân mến`, `chúng ta hãy cùng nhau`.

Chỉ ra cả cách diễn đạt dịch từng chữ từ tiếng Anh.

### `V8` Chính tả, dấu thanh và ngữ pháp tiếng Việt
Kiểm tra các lỗi tiếng Việt sau trong tài liệu, bình luận mã, chuỗi giao diện và nội dung PR:
- Sai hoặc thiếu dấu thanh, nhầm dấu hỏi/ngã, sai quy tắc đặt dấu thanh (`hòa` vs `hoà` không thống nhất trong cùng tài liệu).
- Lỗi chính tả thường gặp (`sử lý` -> `xử lý`, `sát nhập` -> `sáp nhập`, `chuẩn đoán` -> `chẩn đoán`, `dành` vs `giành`, `truy suất` -> `truy xuất`).
- Câu bị động dịch nguyên văn từ tiếng Anh (`được sử dụng để được chạy bởi...`), câu thiếu chủ ngữ/vị ngữ, viết tắt tùy tiện (`ko`, `dc`, `mn`), hoặc dư khoảng trắng trước dấu câu.
