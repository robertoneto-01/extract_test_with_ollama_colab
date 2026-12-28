import base64
import io
import json
import os
import time
from dataclasses import asdict, dataclass
from pathlib import Path

import requests
import yaml
from openpyxl import Workbook, load_workbook
from openpyxl.worksheet.datavalidation import DataValidation
from PIL import Image, ImageOps

IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png"}
REVIEW_HEADER = ["imagem", "classe", "campo", "sugestao", "status", "valor_correto"]
REVIEW_STATUS = ["ok", "corrigir", "ilegivel", "ausente"]


@dataclass(frozen=True)
class AnnotationConfig:
    host: str
    model: str
    context_length: int
    max_output_tokens: int
    timeout_seconds: int
    images_dir: Path
    output_dir: Path
    max_side: int
    jpeg_quality: int
    max_images: int
    prompt_version: str
    prompt_text: str
    document_fields: dict[str, dict[str, str]]


@dataclass(frozen=True)
class DocumentImage:
    path: Path
    image_id: str
    document_class: str


@dataclass(frozen=True)
class Annotation:
    image_id: str
    document_class: str
    model: str
    prompt_version: str
    latency_seconds: float
    fields: dict[str, str | None]


def load_config(config_path: Path) -> AnnotationConfig:
    raw = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    config = AnnotationConfig(
        host=raw["ollama"]["host"],
        model=raw["ollama"]["model"],
        context_length=raw["ollama"]["context_length"],
        max_output_tokens=raw["ollama"]["max_output_tokens"],
        timeout_seconds=raw["ollama"]["timeout_seconds"],
        images_dir=Path(raw["paths"]["images_dir"]),
        output_dir=Path(raw["paths"]["output_dir"]),
        max_side=raw["image"]["max_side"],
        jpeg_quality=raw["image"]["jpeg_quality"],
        max_images=raw["run"]["max_images"],
        prompt_version=raw["prompt"]["version"],
        prompt_text=raw["prompt"]["text"],
        document_fields=raw["document_fields"],
    )
    return config


def run_directory(config: AnnotationConfig) -> Path:
    model_name = config.model.replace(":", "_").replace("/", "_")
    directory = config.output_dir / f"{model_name}__{config.prompt_version}"
    return directory


def find_images(config: AnnotationConfig) -> list[DocumentImage]:
    if not config.images_dir.is_dir():
        raise FileNotFoundError(f"Pasta de imagens não encontrada: {config.images_dir}")
    images: list[DocumentImage] = []
    for class_dir in sorted(path for path in config.images_dir.iterdir() if path.is_dir()):
        if class_dir.name not in config.document_fields:
            print(f"Pasta ignorada, sem campos no YAML: {class_dir.name}", flush=True)
            continue
        for path in sorted(class_dir.iterdir()):
            if path.suffix.lower() in IMAGE_SUFFIXES:
                images.append(DocumentImage(path, f"{class_dir.name}/{path.name}", class_dir.name))
    return images


def select_images(images: list[DocumentImage], limit: int) -> list[DocumentImage]:
    if limit <= 0:
        return images
    by_class: dict[str, list[DocumentImage]] = {}
    for image in images:
        by_class.setdefault(image.document_class, []).append(image)
    selected: list[DocumentImage] = []
    largest_class = max((len(group) for group in by_class.values()), default=0)
    for position in range(largest_class):
        selected.extend(group[position] for group in by_class.values() if position < len(group))
    return selected[:limit]


def encode_image(path: Path, max_side: int, jpeg_quality: int) -> str:
    with Image.open(path) as source:
        image = ImageOps.exif_transpose(source).convert("RGB")
    image.thumbnail((max_side, max_side), Image.Resampling.LANCZOS)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=jpeg_quality)
    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    return encoded


def build_schema(field_names: list[str]) -> dict[str, object]:
    nullable_text = {"anyOf": [{"type": "string"}, {"type": "null"}]}
    schema: dict[str, object] = {
        "type": "object",
        "properties": {name: nullable_text for name in field_names},
        "required": field_names,
    }
    return schema


def build_prompt(config: AnnotationConfig, document_class: str) -> str:
    descriptions = config.document_fields[document_class]
    field_lines = "\n".join(f"- {name}: {description}" for name, description in descriptions.items())
    prompt = config.prompt_text.format(document_class=document_class, fields=field_lines)
    return prompt


def clean_value(value: str | None) -> str | None:
    if value is None or value.strip().lower() in {"", "null"}:
        return None
    return value.strip()


def parse_fields(content: str, field_names: list[str]) -> dict[str, str | None]:
    raw = json.loads(content)
    missing = [name for name in field_names if name not in raw]
    if missing:
        raise ValueError(f"campos ausentes na resposta: {missing}")
    fields = {name: clean_value(raw[name]) for name in field_names}
    return fields


def annotate_image(image: DocumentImage, config: AnnotationConfig) -> Annotation:
    field_names = list(config.document_fields[image.document_class])
    payload = {
        "model": config.model,
        "stream": False,
        "format": build_schema(field_names),
        "options": {
            "temperature": 0,
            "num_ctx": config.context_length,
            "num_predict": config.max_output_tokens,
        },
        "messages": [
            {
                "role": "user",
                "content": build_prompt(config, image.document_class),
                "images": [encode_image(image.path, config.max_side, config.jpeg_quality)],
            }
        ],
    }
    started_at = time.perf_counter()
    response = requests.post(f"{config.host}/api/chat", json=payload, timeout=config.timeout_seconds)
    response.raise_for_status()
    body = response.json()
    if body.get("done_reason") == "length":
        raise ValueError("resposta cortada, aumente max_output_tokens")
    annotation = Annotation(
        image_id=image.image_id,
        document_class=image.document_class,
        model=config.model,
        prompt_version=config.prompt_version,
        latency_seconds=round(time.perf_counter() - started_at, 2),
        fields=parse_fields(body["message"]["content"], field_names),
    )
    return annotation


def annotation_path(directory: Path, image_id: str) -> Path:
    path = directory / "json" / f"{image_id}.json"
    return path


def save_annotation(annotation: Annotation, directory: Path) -> None:
    path = annotation_path(directory, annotation.image_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(".tmp")
    temporary_path.write_text(json.dumps(asdict(annotation), ensure_ascii=False, indent=2), encoding="utf-8")
    temporary_path.replace(path)


def create_review_workbook() -> Workbook:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "revisao"
    sheet.append(REVIEW_HEADER)
    sheet.freeze_panes = "A2"
    for column, width in zip("ABCDEF", (38, 14, 24, 42, 12, 42)):
        sheet.column_dimensions[column].width = width
    status_rule = DataValidation(type="list", formula1=f'"{",".join(REVIEW_STATUS)}"', allow_blank=True)
    status_rule.add("E2:E20000")
    sheet.add_data_validation(status_rule)
    return workbook


def update_review(directory: Path) -> int:
    review_path = directory / "revisao.xlsx"
    workbook = load_workbook(review_path) if review_path.exists() else create_review_workbook()
    sheet = workbook["revisao"]
    known_rows = {(row[0], row[2]) for row in sheet.iter_rows(min_row=2, values_only=True)}
    added_rows = 0
    for path in sorted((directory / "json").rglob("*.json")):
        annotation = json.loads(path.read_text(encoding="utf-8"))
        for field_name, value in annotation["fields"].items():
            if (annotation["image_id"], field_name) in known_rows:
                continue
            row_index = sheet.max_row + 1
            row_values = [annotation["image_id"], annotation["document_class"], field_name, value, None, None]
            for column_index, cell_value in enumerate(row_values, start=1):
                cell = sheet.cell(row=row_index, column=column_index, value=cell_value)
                # Texto puro preserva zeros à esquerda e impede fórmulas vindas do OCR
                cell.number_format = "@"
                if cell_value is not None:
                    cell.data_type = "s"
            added_rows += 1
    if added_rows:
        workbook.save(review_path)
    return added_rows


def run(config: AnnotationConfig) -> int:
    directory = run_directory(config)
    images = select_images(find_images(config), config.max_images)
    pending = [image for image in images if not annotation_path(directory, image.image_id).exists()]
    print(f"{len(images)} imagens selecionadas, {len(pending)} pendentes", flush=True)
    failures = 0
    for position, image in enumerate(pending, start=1):
        try:
            annotation = annotate_image(image, config)
        except (requests.RequestException, ValueError, OSError) as error:
            failures += 1
            print(f"[{position}/{len(pending)}] {image.image_id}: FALHOU ({type(error).__name__}: {error})", flush=True)
            continue
        save_annotation(annotation, directory)
        filled = sum(value is not None for value in annotation.fields.values())
        summary = f"{filled}/{len(annotation.fields)} campos em {annotation.latency_seconds}s"
        print(f"[{position}/{len(pending)}] {image.image_id}: {summary}", flush=True)
    if (directory / "json").exists():
        print(f"{update_review(directory)} linhas novas em {directory / 'revisao.xlsx'}", flush=True)
    return failures


def main() -> None:
    config = load_config(Path(os.environ.get("ANNOTATION_CONFIG", "/content/annotation.yaml")))
    failures = run(config)
    print(f"Concluído com {failures} falhas. Rode de novo para tentar as que falharam.", flush=True)


if __name__ == "__main__":
    main()
