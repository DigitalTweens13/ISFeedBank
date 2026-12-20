"""Fetch only the two pinned public encoders. No review data is uploaded."""
import json
import os
from pathlib import Path
from huggingface_hub import snapshot_download

def main():
    catalog = json.loads(Path('review_topics/catalog_v1.json').read_text())
    for name, revision, path in [
        ('deepvk/RuModernBERT-small','06d09cc59b2c4f61cb84e398e96e17aeead5b8b8','SENTIMENT_ENCODER'),
        (catalog['encoder'],catalog['revision'],'TOPIC_ENCODER'),
    ]:
        dest=Path(os.environ[path])
        marker=dest/'.revision'
        if marker.exists() and marker.read_text()==revision and (dest/'model.safetensors').exists():
            continue
        snapshot_download(name, revision=revision, local_dir=dest,
                          allow_patterns=['*.json','model.safetensors','tokenizer.model','vocab.txt'])
        marker.write_text(revision)

if __name__=='__main__':
    main()
