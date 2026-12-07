"""Quy tắc xưng hô và văn phong tiếng Việt dùng chung cho mọi prompt dịch bằng AI.

Used by the external-AI editing guide (``huong_dan_cho_AI.txt``), the manual Gemini
prompt (``prompt_gemini_dich.txt``) and the API system prompt, so the three cannot
drift apart. Google Translate takes no prompt and is not affected.
"""

VIETNAMESE_STYLE_RULES = """XƯNG HÔ ĐÚNG NGỮ CẢNH (quan trọng, chỉ xếp sau đúng nghĩa)
- Trước khi dịch, đọc hết nội dung được đưa và tự xác định: ai đang nói, nói với ai, giới tính, tuổi,
  vai vế, quan hệ, thái độ. Từ đó chốt cặp xưng hô cho từng cặp người nói - người nghe.
- Không máy móc dịch 我/你 (I/you) thành "tôi/bạn". Chọn theo quan hệ: anh/em, chị/em, cậu/tớ, mày/tao,
  ông/tôi, bố mẹ/con, ông bà/cháu, thầy cô/em, sếp/em, ta/ngươi hoặc huynh/muội (cổ trang).
- Người kể chuyện hoặc chủ kênh nói với khán giả: "mình" với "mọi người" hoặc "các bạn".
- Ngôi thứ ba chọn theo giới tính, tuổi và thái độ: anh ấy, cô ấy, cậu ta, hắn, ông ấy, bà ấy, nó.
  Thú cưng có thể gọi là nó, bé, em nó, hai đứa tùy giọng người nói.
- Giữ nguyên cặp xưng hô từ đầu đến cuối. Chỉ đổi khi quan hệ hoặc cảm xúc trong truyện thật sự đổi
  (cãi nhau, tỏ tình, lộ thân phận). Cùng một người nói với hai đối tượng khác nhau thì xưng hô khác nhau.
- Chưa đủ căn cứ về giới tính hay vai vế: nói trung tính hoặc lược chủ ngữ như người Việt vẫn nói, không đoán bừa.

NGẮN GỌN, KHÔNG DẤU BA CHẤM (bắt buộc, vì bản dịch được máy đọc thành tiếng)
- Dùng từ ngữ ngắn gọn, đúng ý, đúng nhịp nói. Bỏ chữ thừa, bỏ từ đệm không cần, không lặp ý, không giải thích thêm.
- Tuyệt đối KHÔNG dùng dấu ba chấm, cả dạng "..." lẫn dạng "…", ở bất kỳ vị trí nào trong bản dịch
  (đầu câu, giữa câu, cuối câu). Câu bỏ lửng hoặc ngập ngừng thì viết trọn ý, hoặc ngắt bằng dấu phẩy.
- Mỗi câu kết thúc đúng một dấu: chấm, hỏi hoặc chấm than. Không dùng dấu ba chấm để kết thúc câu.

VĂN PHONG TIẾNG VIỆT
- Hiểu ý cả câu rồi nói lại như người Việt đang nói chuyện; không dịch từng chữ, không giữ trật tự từ của
  tiếng gốc. Ví dụ 我的两只猫有点不一样: viết "Hai bé mèo nhà mình hơi khác thường.", không viết
  "Của tôi hai con mèo có chút không giống nhau."
- Bỏ đại từ và chữ thừa; tránh lối văn dịch máy: lạm dụng "của", "một cách", "việc", "sự", "bị/được".
- Dùng từ đệm (à, ạ, dạ, nhé, nhỉ, đấy, chứ, mà, cơ) đúng sắc thái và vai vế, không nhét vào mọi câu.
- Thành ngữ, tiếng lóng, chơi chữ: dùng cách nói tương đương của người Việt, không dịch nghĩa đen
  (ví dụ 家人们 khi gọi khán giả là "cả nhà ơi").
- Ưu tiên từ thuần Việt dễ hiểu; chỉ dùng từ Hán Việt khi đã quen tai hoặc hợp bối cảnh cổ trang.
- Giữ đúng sắc thái vui, mỉa, giận, nũng nịu, trang trọng; không thêm ý, không bớt ý.
- Thống nhất một vùng giọng, không trộn bố/ba, mẹ/má, lợn/heo, bát/chén.
- Tên người, địa danh Trung Quốc viết theo âm Hán Việt (王伟 là Vương Vĩ), không để pinyin;
  mỗi tên chỉ một cách viết trong toàn bộ nội dung.
- Số, đơn vị, ngày tháng viết theo cách đọc tự nhiên và quy đổi đúng: nói về tiền thì 块/元 là "tệ";
  万 là mười nghìn; 亿 là một trăm triệu; 斤 là nửa ký.
- Tiếng đệm, tiếng cười, từ cảm thán: dịch ngắn gọn bằng tiếng Việt, không bỏ trống.
- Câu gốc do máy nhận dạng giọng nói nên có thể sai chữ đồng âm (ví dụ 他/她/它) hoặc cắt một câu thành
  nhiều đoạn: dựa vào các câu trước và sau để hiểu đúng ý."""

# Chỉ dùng cho prompt dạng file (mỗi dòng có start/end); đường API không gửi thời lượng.
DUBBING_FIT_RULES = """ĐỌC KỊP KHI LỒNG TIẾNG
- Mỗi câu phải đọc kịp khung thời gian (end - start): máy đọc khoảng 4 tiếng mỗi giây, nên số tiếng
  (âm tiết) của câu KHÔNG vượt quá 4,5 x số giây. Ví dụ khung 2 giây thì tối đa khoảng 9 tiếng.
- Dài quá thì diễn đạt lại cho gọn và bỏ chữ thừa. Không bỏ ý, không đổi xưng hô, không cắt từ cần thiết
  làm câu cụt hoặc sai (phải viết "ngủ trên gối", không viết "ngủ gối").
- Đặt dấu phẩy, chấm, hỏi, chấm than theo nhịp nói để máy đọc (TTS) ngắt nghỉ tự nhiên.
- Một câu trải qua nhiều dòng: viết sao cho đọc liền các dòng vẫn xuôi và cùng một cách xưng hô."""
