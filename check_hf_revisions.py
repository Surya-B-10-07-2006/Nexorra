import subprocess, sys

script = """
from transformers.models.vit.modeling_vit import ViTModel
from transformers import ViTConfig
cfg = ViTConfig()
m = ViTModel(cfg)
keys = list(m.state_dict().keys())
sample = next((k for k in keys if 'layer.0' in k or 'layers.0' in k), keys[0])
style = 'q_proj' if 'q_proj' in sample else 'encoder.layer'
import transformers
print(transformers.__version__, style)
"""

for ver in ['4.55.0', '4.56.0', '4.57.0', '4.57.6']:
    subprocess.run([sys.executable, '-m', 'pip', 'install', '-q', f'transformers=={ver}'], capture_output=True)
    r = subprocess.run([sys.executable, '-c', script], capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip()[:100])
