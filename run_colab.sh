#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

SESSION="${SESSION:-ocr}"

case "${1:-}" in
  start)
    colab new -s "$SESSION" --gpu T4
    colab drivemount -s "$SESSION"
    colab upload -s "$SESSION" annotation.yaml /content/annotation.yaml
    colab exec -s "$SESSION" -f setup_ollama.py --timeout 1800
    ;;
  annotate)
    colab upload -s "$SESSION" annotation.yaml /content/annotation.yaml
    colab exec -s "$SESSION" -f annotate.py --timeout 600
    ;;
  stop)
    colab stop -s "$SESSION"
    ;;
  *)
    echo "Uso: $0 {start|annotate|stop}"
    exit 1
    ;;
esac
