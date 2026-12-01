"""AgroVision v0.3: heuristic *candidate* foliage regions and color anomaly localization.

NOT semantic leaf-instance segmentation; no disease or pest classifier is used.
"""
from __future__ import annotations
import cv2
import numpy as np

MAX_SIDE = 1100


def analyze_auto_leaves(image, max_regions=40):
    if image is None or image.ndim != 3 or image.shape[2] != 3:
        raise ValueError('Se requiere imagen BGR de 3 canales')
    h, w = image.shape[:2]
    scale = min(1.0, MAX_SIDE / max(h, w))
    small = cv2.resize(image, (max(1, round(w*scale)), max(1, round(h*scale))), interpolation=cv2.INTER_AREA) if scale < 1 else image.copy()
    sh, sw = small.shape[:2]
    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    hue, sat, val = cv2.split(hsv)
    # Broad vegetation-hued pixels; NOT specific to species or leaf anatomy.
    plausible = ((hue >= 17) & (hue <= 95) & (sat >= 38) & (val >= 35))
    plausible = plausible.astype(np.uint8) * 255
    kernel = np.ones((5, 5), np.uint8)
    plausible = cv2.morphologyEx(plausible, cv2.MORPH_CLOSE, kernel)
    plausible = cv2.morphologyEx(plausible, cv2.MORPH_OPEN, np.ones((3,3), np.uint8))
    contours, _ = cv2.findContours(plausible, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    area_full = sh*sw
    min_area = max(90, area_full * 0.0007)
    contours = [c for c in contours if cv2.contourArea(c) >= min_area]
    contours.sort(key=cv2.contourArea, reverse=True)
    contours = contours[:max_regions]
    overlay = small.copy()
    mask_of_regions = np.zeros((sh,sw),np.uint8)
    region_data=[]
    yy = (hue >= 17) & (hue <= 36) & (sat >= 45) & (val >= 90)
    bb = (hue >= 3) & (hue <= 22) & (sat >= 40) & (val >= 35) & (val <= 180)
    for i,c in enumerate(contours,1):
        region_mask = np.zeros((sh,sw),np.uint8)
        cv2.drawContours(region_mask,[c],-1,255,-1)
        # Color percent limited to plausible vegetation colors within each region.
        region_mask = cv2.bitwise_and(region_mask,plausible)
        size = int(np.count_nonzero(region_mask))
        if size < min_area: continue
        cv2.bitwise_or(mask_of_regions, region_mask, dst=mask_of_regions)
        x,y,rw,rh=cv2.boundingRect(c)
        contour_area=float(cv2.contourArea(c))
        rect_area=max(1,rw*rh)
        fraction=contour_area/area_full
        aspect=max(rw,rh)/max(1,min(rw,rh))
        # Larger connected foliage/leaf-overlap groups must not be represented as single leaves.
        leaf_like=(fraction<0.20 and aspect>=1.25 and contour_area/rect_area>=0.32 and min(rw,rh)>=12)
        kind='candidato_hoja_no_verificado' if leaf_like else 'region_vegetacion_agrupada'
        yellow = (yy & (region_mask>0))
        brown = (bb & (region_mask>0))
        yellow_pct=round(float(np.count_nonzero(yellow))*100/size,2)
        brown_pct=round(float(np.count_nonzero(brown))*100/size,2)
        suspicious = yellow | brown
        # Localization: bounding boxes for connected colored patches (not lesions proven).
        nc,labels,stats,centroids=cv2.connectedComponentsWithStats(suspicious.astype(np.uint8),8)
        patches=[]
        for j in range(1,nc):
            px,py,pw,ph,pa=map(int,stats[j])
            if pa < max(14,int(size*0.004)):continue
            patches.append({'bbox_normalized':[round(px/sw,4),round(py/sh,4),round((px+pw)/sw,4),round((py+ph)/sh,4)],
                            'pixels_scaled':pa,'kind':'variacion_amarilla_o_parda'})
        patches.sort(key=lambda p:p['pixels_scaled'],reverse=True)
        patches=patches[:12]
        cv2.drawContours(overlay,[c],-1,(255,80,220),2)
        cv2.rectangle(overlay,(x,y),(x+rw,y+rh),(255,170,60),1)
        for patch in patches:
            ax,ay,bx,by=patch['bbox_normalized']
            cv2.rectangle(overlay,(round(ax*sw),round(ay*sh)),(round(bx*sw),round(by*sh)),(0,40,255),2)
        region_data.append({
            'id':f'region_{i:02d}', 'kind':kind,
            'bbox_normalized':[round(x/sw,4),round(y/sh,4),round((x+rw)/sw,4),round((y+rh)/sh,4)],
            'area_percent_of_frame':round(100*fraction,2),
            'yellowish_percent_heuristic':yellow_pct,
            'brownish_percent_heuristic':brown_pct,
            'visual_variation_boxes':patches,
            'diagnosis':'no_concluyente',
        })
    gray=cv2.cvtColor(small,cv2.COLOR_BGR2GRAY)
    sharpness=float(cv2.Laplacian(gray,cv2.CV_64F).var())
    # Observational only: a visible color difference does not establish disease.
    reviewed=[r for r in region_data if r['kind']=='candidato_hoja_no_verificado']
    variation=[r for r in region_data if r['yellowish_percent_heuristic']+r['brownish_percent_heuristic']>=7 and r['visual_variation_boxes']]
    reasons=[]
    if sharpness<28: reasons.append('posible_desenfoque')
    if not reviewed:reasons.append('no_se_pudieron_aislar_hojas_individuales')
    if not variation:reasons.append('sin_variaciones_cromaticas_localizadas_suficientes')
    status='revision_visual' if variation and sharpness>=28 else 'no_concluyente'
    summary={
       'method':'segmentacion_heuristica_color_y_contornos',
       'region_count':len(region_data),
       'unverified_leaf_candidate_count':len(reviewed),
       'grouped_vegetation_regions':len(region_data)-len(reviewed),
       'regions_with_color_variation':len(variation),
       'sharpness_laplacian_variance':round(sharpness,1),
       'observation_status':status,
       'diagnosis':'no_concluyente',
       'insufficient_evidence_reasons':reasons,
       'warning':'Candidatos por color y geometria, no segmentacion real de hojas. Amarillo/pardo no prueba plagas, hongos o tratamientos.',
       'regions':region_data,
    }
    # Image-size output for simple visual inspection.
    if scale<1:
        overlay=cv2.resize(overlay,(w,h),interpolation=cv2.INTER_LINEAR)
        mask_of_regions=cv2.resize(mask_of_regions,(w,h),interpolation=cv2.INTER_NEAREST)
    return summary,{'auto_leaf_overlay.png':overlay,'auto_vegetation_regions.png':mask_of_regions}
