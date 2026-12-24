# Chụp mọi màn hình ra E:\dubbing-extractor\rust-shots
export SHOTS=E:/dubbing-extractor/rust-shots; bash "$(dirname "$0")/chay.sh" test --release -p dubbing-studio -- --nocapture
