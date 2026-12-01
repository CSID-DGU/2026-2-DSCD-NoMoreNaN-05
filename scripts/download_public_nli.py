"""Download one explicitly authorized public Korean NLI checkpoint, pinned by SHA."""
from pathlib import Path
import hashlib
import json
import os
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from claim_verification.agentic.common import save

REPO='Huffon/klue-roberta-base-nli'
REVISION='3778d23ecb30a63babb17f5efb37b1493b08d975'
DEST=ROOT/'local_models/klue_roberta_nli'


def main():
    os.environ['HF_HUB_DISABLE_IMPLICIT_TOKEN']='1'
    os.environ['HF_HUB_DISABLE_XET']='1'
    from huggingface_hub import HfApi,snapshot_download
    DEST.mkdir(parents=True,exist_ok=True)
    info=HfApi(token=False).model_info(REPO,revision=REVISION,files_metadata=True)
    if info.sha!=REVISION:raise ValueError('Pinned public checkpoint revision mismatch')
    revision=info.sha;print('PINNED',REPO,revision,flush=True)
    save(DEST/'download_state.json',dict(status='downloading',repo=REPO,revision=revision))
    path=Path(snapshot_download(REPO,revision=revision,local_dir=str(DEST/'snapshot'),token=False,
        allow_patterns=['config.json','pytorch_model.bin','model.safetensors','tokenizer.json','tokenizer_config.json','special_tokens_map.json','vocab.txt','README.md'],max_workers=2))
    cfg=json.loads((path/'config.json').read_text(encoding='utf-8'))
    if {int(k):v.casefold() for k,v in cfg['id2label'].items()}!={0:'entailment',1:'neutral',2:'contradiction'}:raise ValueError('Unverified NLI label mapping')
    hashes={}
    for f in path.iterdir():
        if not f.is_file():continue
        h=hashlib.sha256()
        with f.open('rb') as stream:
            for part in iter(lambda:stream.read(4*1024*1024),b''):h.update(part)
        hashes[f.name]=h.hexdigest()
    manifest=dict(repo=REPO,revision=revision,model_id=REPO+'@'+revision,local_path=str(path),
        id2label=cfg['id2label'],files_sha256=hashes,trust_remote_code=False,weights_only=True,
        source='https://huggingface.co/'+REPO,config_source='https://huggingface.co/'+REPO+'/blob/'+revision+'/config.json',
        note='Public NLI checkpoint newly selected with user authorization. Not the unidentified earlier team checkpoint. Existing thresholds retained without gold tuning.')
    save(DEST/'manifest.json',manifest);save(DEST/'download_state.json',dict(status='complete',repo=REPO,revision=revision))
    print('COMPLETE',str(DEST/'manifest.json'),flush=True)


if __name__=='__main__':main()
