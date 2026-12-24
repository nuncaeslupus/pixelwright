"""base.py painting masks out_prefix : C (silhouettes .7, inside .25), soft (.5/.15), plain"""
import sys, numpy as np
from PIL import Image
from pixelwright import flow; from pixelwright.core.image import RGBImage
src,D,out=sys.argv[1:4]
q=np.load(sys.argv[2]+'.npy')
e=np.zeros(q.shape,bool)
for ax in (0,1): e|=(2*q-np.roll(q,3,ax)-np.roll(q,-3,ax))>.012
e[:3]=e[-3:]=0; e[:,:3]=e[:,-3:]=0
m=(e.reshape(180,6,320,6).mean((1,3))>.12)[...,None]
im=RGBImage(np.asarray(Image.open(src).convert('RGBA')))
r={k:flow.reduce_to_canvas(im,(320,180),ink=k).rgba[...,:3].astype(float) for k in (0,.15,.25,.5,.7)}
for n,a in {'C':np.where(m,r[.7],r[.25]),'soft':np.where(m,r[.5],r[.15]),'plain':r[0]}.items(): Image.fromarray(a.round().astype(np.uint8)).save(f'{out}-{n}.png')
