from ultralytics import YOLO

# Ini akan otomatis mendownload model dasar YOLOv8
model = YOLO("yolov8n.pt") 

print("Model berhasil didownload! Silakan cari file yolov8n.pt di folder ini.")