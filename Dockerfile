FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --create-home app
COPY block_letters.py letters.npz notebook.npz notebook_words.txt community.py study.py math_editor.py photo_ocr.py hand_model.npz ocr_model.npz sbornik_weights.json sbornik_ai.py owner.py main.py ai_backend.py run_local_ai.py check_ai.py seed_materials.py lessons.json ./
COPY static ./static
RUN mkdir /app/data && chown app:app /app/data
USER app
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
