from app.ingestion.loaders.ocr.ocr import OCREngine

ocr = OCREngine()

result = ocr.recognize("data/invoice.png")

print("\n========== OCR ENGINE ==========")
print(ocr.engine_name)

print("\n========== OCR RESULT ==========")

for item in result["text"]:
    print(item)
