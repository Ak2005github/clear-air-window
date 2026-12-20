"""Use the export's NumPy prediction path without shipping SciPy or sklearn."""
import hashlib,json,types
from pathlib import Path
import numpy as np
ROOT=Path(__file__).resolve().parent/'bundle'
def haversine_distances(a,b):
    d=(a[:,None,:]-b[None,:,:])/2
    h=np.sin(d[:,:,0])**2+np.cos(a[:,0,None])*np.cos(b[None,:,0])*np.sin(d[:,:,1])**2
    return 2*np.arcsin(np.sqrt(np.clip(h,0,1)))
src=(ROOT/'inference.py').read_bytes()
if hashlib.sha256(src).hexdigest()!=json.loads((ROOT/'integrity.json').read_text())['inference.py']:
    raise ValueError('Bundle mismatch')
m=types.ModuleType('inference')
m.haversine_distances=haversine_distances
exec(compile(src.replace(b'from sklearn.metrics.pairwise import haversine_distances',b''),'inference.py','exec'),m.__dict__)
m.FrozenHGB._compile_optional=lambda self: None
