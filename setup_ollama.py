import os
import shutil
import subprocess
import time
from pathlib import Path

import requests
import yaml

LOG_PATH = Path("/content/ollama.log")
STARTUP_SECONDS = 60


def install_ollama() -> None:
    if shutil.which("ollama"):
        return
    print("Instalando o Ollama...", flush=True)
    subprocess.run("apt-get update -qq && apt-get install -y -qq zstd pciutils", shell=True, check=True)
    subprocess.run("curl -fsSL https://ollama.com/install.sh | sh", shell=True, check=True)


def is_server_ready(host: str) -> bool:
    try:
        ready = requests.get(f"{host}/api/version", timeout=2).ok
    except requests.RequestException:
        ready = False
    return ready


def start_server(host: str) -> None:
    if is_server_ready(host):
        return
    with LOG_PATH.open("ab") as log_file:
        subprocess.Popen(["ollama", "serve"], stdout=log_file, stderr=log_file, start_new_session=True)
    for _ in range(STARTUP_SECONDS):
        if is_server_ready(host):
            return
        time.sleep(1)
    raise RuntimeError(f"O Ollama não subiu. Veja {LOG_PATH}")


def pull_model(model: str) -> None:
    print(f"Baixando {model}...", flush=True)
    subprocess.run(["ollama", "pull", model], check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def main() -> None:
    config_path = Path(os.environ.get("ANNOTATION_CONFIG", "/content/annotation.yaml"))
    settings = yaml.safe_load(config_path.read_text(encoding="utf-8"))["ollama"]
    install_ollama()
    start_server(settings["host"])
    pull_model(settings["model"])
    print("Ollama pronto.", flush=True)


if __name__ == "__main__":
    main()
