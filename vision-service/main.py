"""CLI: python main.py --image photo.jpg --output outputs/example [--roi x1,y1,x2,y2]"""
import argparse
import json
from processor import save_output

def main():
    parser = argparse.ArgumentParser(description="AgroVision AI - analisis exploratorio RGB")
    parser.add_argument("--image", required=True, help="Imagen JPG/PNG del dron")
    parser.add_argument("--output", default="outputs/analisis", help="Directorio de salida")
    parser.add_argument("--roi", help="x1,y1,x2,y2 normalizados en 0..1")
    args = parser.parse_args()
    report = save_output(args.image, args.output, args.roi)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Archivos generados: {args.output}")

if __name__ == "__main__":
    main()
