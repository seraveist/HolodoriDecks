import hashlib, re, json
from collections import Counter
from io import StringIO
from holodori_asset_tools import catalog
from holodori_asset_tools.crypto.resource import decrypt
from httpx import HTTPError
from holodori_decksim.chart_assets import fetch_catalog, verify_resource, sus_cells
from holodori_decksim.master_source import request_bytes
from holodori.scores import chart_metadata, load_sus

specs = [["m0333:EXPERT","chart_m0333_expert.sus","761cf1b5a26cd8fdb47bd8503899c7af","b8b5cc75f444340f0bf0b043c3818220e3c5146a76e153cf760d449293f0accd"],["m0340:EXPERT","chart_m0340_expert.sus","1e86aef26e4871833187feaff3e2d4bc","21013dadffd32e265fba27794bb2f2b54cc69cdf64f9c347968ed6e6654ae6db"],["m0342:EXPERT","chart_m0342_expert.sus","6b8d258862f9304bd298e9a2090b9e94","590d98225c545f2e3739cf75b348625c44d4964356eda6d7ab2ed9079472d60c"],["m0342:HARD","chart_m0342_hard.sus","6fd3d73b89a90a388a4d8ee32dbe710e","07486333404ee1406b0b5f7553fa6164bf34d30c58e95eb45cb21500e8390d52"],["m0350:EXPERT","chart_m0350_expert.sus","e88283e9e85c1d2a4210a8fc4ead3031","ff6864d6c9fd9dd089f1c30a66e33bc8841527d01877fedac8ea9765037b3ec8"],["m0361:EXPERT","chart_m0361_expert.sus","cf7a8f9269d9e1fd8ecb469b37d19464","47dbc17fc25bcbddc63ef2759cc849a9e0ffd813301eb51cf068734d4648d5ef"],["m0365:EXPERT","chart_m0365_expert.sus","d18d7f4216b923ddde4061fb58f216a8","ec9034088e01c610a8f446f22c817a4e5a5bd2980e424d3669d2cb3a17f3190f"],["m0366:EXPERT","chart_m0366_expert.sus","a0bcaca8d089a8fe0565a3d2b46edeae","c8c3f317734b4f22c60f79afb80245ea48684c673268cfeb800b6204b450cafd"],["m0366:HARD","chart_m0366_hard.sus","9da408ea19c345ad461ee5f541c7ac5c","ac059acd0fa7ef64a68f41aeb77665cb835f30105d76cac874e30782c865bb0f"],["m0367:EXPERT","chart_m0367_expert.sus","68ccdb347bba8d9c504d25deeb0f7c1a","efeede1a1fd4d674d5e27ab8631ebeaeab0f1d5dcc5a6ab0617081b7f1258f95"],["m0378:EXPERT","chart_m0378_expert.sus","e271d68b68041023e62c2c0faa27e1bd","c9b0bbff9d633862b1374031bacef818f8e9d653905cf8c89d4a8a71179c2ff9"],["m0387:EXPERT","chart_m0387_expert.sus","fb0c9a8647f574d1e58c232f88f15812","ed181e9b1ea20f7114f240b9e635acb1e33d9e3cdf927b444a8d4b83df882e78"],["m0398:EXPERT","chart_m0398_expert.sus","86879451a27ccfb5eede368dfff9386d","fe50a58db46418875fb22e9983377961b5eb256edd72ddeb53c22c2c66f0333e"],["m0411:EASY","chart_m0411_easy.sus","e0172e7f6e720a7149adf6ab44a3c271","ef8c43178184969c131a7b6dd2aaaa95c350f09fc55aa67c23ca8ffa9c97f83b"],["m0411:EXPERT","chart_m0411_expert.sus","c6eafc9f56d79ad9b09c036fcb3944a3","b1fbdbb5fd15be81297f3ac98a46842d3f19d44fd146a38f9bf5298d4a288bc8"],["m0411:HARD","chart_m0411_hard.sus","c09f8823a6d60dc51079785797221e6d","ded9f28fc9ad5191c7ce968e09fa04ca32675626d57d610a707ace41660b0010"],["m0411:NORMAL","chart_m0411_normal.sus","ddf1281d671e86ba8b82c028f193744e","a9701d729cb7083557836f6618fdb5749421856699e84b77c4c2773b116d5b65"],["m0413:EXPERT","chart_m0413_expert.sus","603dd5e583c2b4f1b5f6671b875583fb","e161a728bb70a0ad2a716c2261ba7fc0920d6c333d9565f287ecbb42b4178f44"],["m0525:EXPERT","chart_m0525_expert.sus","8ad3680f19803518e6a9d50a6bc27d6a","ffca5baeeab5e5dd32449fb95a8f40bcb045cc8c8ce35920c48677e69ef2b523"],["m0525:HARD","chart_m0525_hard.sus","773b12269be49f29b209fe541ac06744","36a6a60665282ff3971a628d71e98f7b312cd3cef953dd4fd93a08d607386e42"],["m0530:EXPERT","chart_m0530_expert.sus","4915827f6450bfbab57408f613dbac4f","5154ae36af387d82001f33f35da5122bbb554995d9a242203cf3965680bf7d6a"],["m0549:EXPERT","chart_m0549_expert.sus","b670a088e3b6300d916fff14f6b3773d","9816bc7cbe4fa7646f1e8fd595bdf314389b82a0aef613996102ec963cd16557"],["m0552:EXPERT","chart_m0552_expert.sus","4a2e649a96d37635abdded1d9df7e584","a4dc1d070eb09b600af7c573fdc066d42e412c5bfd9c947a479779e2ea80e9ed"]]
entries = {e.name:e for e in fetch_catalog(catalog.fetch, HTTPError).resources}
for key, name, md5, sha in specs:
    entry=entries[name]
    assert entry.md5==md5
    asset=request_bytes(entry.url)
    verify_resource(asset,md5,entry.size)
    raw=decrypt(asset,name)
    assert hashlib.sha256(raw).hexdigest()==sha
    source=raw.decode('utf-8-sig')
    value=int(re.search(r'^#GHOST_NOTE_COUNT\s+(\d+)',source,re.M)[1])
    damage=int(re.search(r'^#DAMAGE_NOTE_COUNT\s+(\d+)',source,re.M)[1])
    score,lengths=load_sus(StringIO(source))
    guides=[n for n in score.notes if type(n).__name__=='Guide']
    count=Counter()
    stripped=[]
    for line in source.splitlines():
        m=re.fullmatch(r'#\d{3}[0-9a-z]{2}[0-9a-zA-Z][0-9a-fA-F]{4}:\s*([0-9A-Za-z]+)',line.strip())
        if m:
            count.update(x[0] for x in sus_cells(m[1]) if x[0]!='0')
        else:
            stripped.append(line)
    clean,cl=load_sus(StringIO('\n'.join(stripped)+'\n'))
    before,after=chart_metadata(score,lengths),chart_metadata(clean,cl)
    pointLists=[(k,len(v)) for k,v in vars(guides[0]).items() if isinstance(v,list)] if guides and hasattr(guides[0],'__dict__') else []
    pts=sum(len(getattr(g,'midpoints',getattr(g,'points',[]))) for g in guides)
    print('GUIDE_AUDIT',key,'header',value,'damage',damage,'raw_kinds',dict(count),'guides',len(guides),'points',pts,'pointLists',pointLists,'surviving_guides',sum(type(n).__name__=='Guide' for n in clean.notes),'identical',all(before.get(x)==after.get(x) for x in ['notes','skills','fever']),flush=True)
