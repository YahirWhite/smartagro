"""IoU and Dice of binary masks. Ground truth must be manually reviewed.
Usage: python segmentation_metrics.py --prediction mask.png --truth label.png
"""
import argparse
import json
import cv2
import numpy as np


def scores(predicted, truth):
    if predicted.shape != truth.shape:
        raise ValueError('Mascaras con diferentes dimensiones')
    a, b = predicted.astype(bool), truth.astype(bool)
    intersection = int(np.logical_and(a,b).sum())
    union = int(np.logical_or(a,b).sum())
    denom = int(a.sum()+b.sum())
    return {'iou': round(intersection/union,5) if union else 1.,
            'dice': round(2*intersection/denom,5) if denom else 1.}


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--prediction',required=True)
    p.add_argument('--truth',required=True)
    a=p.parse_args()
    pred=cv2.imread(a.prediction,cv2.IMREAD_GRAYSCALE)
    truth=cv2.imread(a.truth,cv2.IMREAD_GRAYSCALE)
    if pred is None or truth is None:
        p.error('No se pudo abrir una o ambas mascaras')
    print(json.dumps(scores(pred>127,truth>127),indent=2))


if __name__=='__main__':
    main()
