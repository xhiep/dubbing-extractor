# Build nhanh khi đang sửa: bash rust/chay.sh <lệnh cargo>. Cần mingw64 (WinLibs) để liên kết.
export PATH="/c/Users/xhiep/AppData/Local/Microsoft/WinGet/Packages/BrechtSanders.WinLibs.POSIX.MSVCRT_Microsoft.Winget.Source_8wekyb3d8bbwe/mingw64/bin:$PATH"
export CARGO_PROFILE_RELEASE_CODEGEN_UNITS=16 CARGO_PROFILE_RELEASE_INCREMENTAL=true
cd "$(dirname "$0")" && cargo "$@"
