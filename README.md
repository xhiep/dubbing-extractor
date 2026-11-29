# Dubbing Extractor v2

Tu dong tai video, transcribe, dich, che sub cu, ghi phu de va long tieng tieng Viet.

## Tinh nang

- Tai video tu Douyin, Bilibili, YouTube
- Transcribe audio bang Whisper (OpenAI)
- Dich sang tieng Viet tu dong
- Phat hien va che sub cu
- Ghi sub moi vao video
- Long tieng tieng Viet bang VieNeu-TTS
- Long tieng qua VoiceStudio local API (`http://127.0.0.1:3900`), dung voice profile da cai
- Clone giong tu file audio mau va nghe thu truc tiep trong UI
- GPU acceleration (NVENC encoding)

## Cai dat

### Yeu cau

- Windows 10/11
- Python 3.11 (tested on 3.11.9)
- NVIDIA GPU (optional, cho NVENC encoding)
- 8GB RAM (16GB recommended cho Whisper large)

### Cai dat nhanh

```bash
# Chay installer bang Python 3.11
py -3.11 scripts\installer.py
```

Installer se:
1. Tao virtual environment trong `venv/`
2. Tai FFmpeg static build
3. Cai cac package Python (yt-dlp, whisper, requests, vieneu)
4. Cai PyTorch voi CUDA support (~2.5GB)
5. Giu pip cache, HuggingFace cache, torch cache va temp trong ngay thu muc project

### VoiceStudio (tuy chon)

Chon `voicestudio` trong Backend TTS, mo VoiceStudio local truoc khi long tieng, sau do chon voice profile. Backend dung OmniVoice qua CUDA neu co san. OmniVoice default weights la CC-BY-NC, chi phu hop muc dich phi thuong mai.

### Dich bang AI (tuy chon)

Mac dinh app dung Google Translate. De dich nhanh va theo ngu canh hon qua server OpenAI-compatible, tao `.env` tu `.env.example`, sau do dien `AI_TRANSLATION_BASE_URL`, `AI_TRANSLATION_API_KEY`, va `AI_TRANSLATION_MODEL`. Vi du endpoint local: `http://localhost:20128/v1`. Key chi nam trong `.env`, khong luu vao giao dien, `config.json`, hay Git. Khoi dong lai app sau khi sua `.env`.

## Su dung

### Chay app

```bash
scripts\run.bat
```

### Kiem tra he thong

```bash
venv\Scripts\python.exe scripts\system_check.py
```

## Cau truc Project

```
dubbing-extractor-v2/
├── src/                  # Source code (modular structure)
├── scripts/              # Installation and run scripts
├── docs/                # Documentation
├── tests/               # Test files
├── venv/                # Virtual environment (auto-created)
├── bin/                 # FFmpeg binaries (auto-downloaded)
├── output/              # Generated videos
├── config.json          # App configuration
└── cookies.txt          # yt-dlp cookies
```

Xem [AGENTS.md](AGENTS.md) de biet chi tiet cau truc.

## Cau hinh

### Bien moi truong (.env)

Copy `.env.example` thanh `.env` va chinh sua:

```bash
WHISPER_MODEL=base      # tiny, base, small, medium, large
TARGET_LANGUAGE=vi      # Ngon ngu dich
OUTPUT_DIR=output       # Thu muc output
DUB_MODE=preset         # preset | clone
DUB_SOURCE_VOLUME=0.18  # Muc am thanh goc khi long tieng
DUB_MIX_MODE=nen_nho    # nen_nho | tat_goc
```

### Whisper Models

| Model  | Size | Speed | Quality |
|--------|------|-------|----------|
| tiny   | 39M  | ~10x  | Low     |
| base   | 74M  | ~5x   | Good    |
| small  | 244M | ~2x   | Better  |
| medium | 769M | ~1x   | Great   |
| large  | 1.5G | ~0.5x | Best    |

## GPU Support

### NVENC Encoding

- **Supported**: NVIDIA GPU voi NVENC
- **Performance**: 3-5x nhanh hon CPU encoding
- **Auto fallback**: Tu dong chuyen sang CPU neu NVENC loi

### Whisper Transcription

- **Current**: Chay tren CPU
- **Reason**: RTX 5060 (sm_120) chua duoc PyTorch ho tro day du
- **Performance**: Van rat nhanh tren CPU

Xem [docs/README_GPU.md](docs/README_GPU.md) de biet chi tiet.

## Troubleshooting

### Whisper qua cham

Giam model size trong config.json:
- `large` -> `medium` (nhanh 2x)
- `medium` -> `small` (nhanh 2x)
- `small` -> `base` (nhanh 2x)

### NVENC encoding loi

App tu dong fallback ve CPU encoding (libx264).

### Loi tai video

Kiem tra cookies.txt:
1. Dang nhap vao website (Douyin/Bilibili)
2. Export cookies bang extension (EditThisCookie)
3. Luu vao `cookies.txt`

## Development

### Cau truc Code

Project da duoc refactor sang modular structure (xem CHANGELOG.md, v2.6):

- `src/modules/downloader/` - Video download
- `src/modules/transcription/` - Whisper + translation
- `src/modules/video_processing/` - FFmpeg operations
- `src/modules/tts/` - VieNeu-TTS + ghep audio long tieng
- `src/utils/` - Utilities
- `src/config.py` - Configuration management

Xem [AGENTS.md](AGENTS.md) de biet quy tac code.

### Chay Tests

```bash
venv\Scripts\python.exe -m pytest tests/
```

## Credits

- **Whisper**: OpenAI
- **yt-dlp**: yt-dlp team
- **FFmpeg**: FFmpeg team
- **Google Translate HTTP**: requests
- **VieNeu-TTS**: pnnbao97 / VieNeu

## License

MIT License

## Phien ban

Ban hien tai: **v2.6** (Tkinter desktop). Lich su thay doi day du: [CHANGELOG.md](CHANGELOG.md).

Ban web (React + FastAPI) dang o nhanh `web-v3`, chua hoan thien.

---

**Quick Start**: `scripts\install.bat` -> `scripts\run.bat`

**Documentation**: See `docs/` folder

**Support**: Check [docs/START_HERE.txt](docs/START_HERE.txt)
