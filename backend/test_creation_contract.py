import json
import subprocess
import sys
import unittest
from unittest.mock import patch
from pathlib import Path
from fastapi.testclient import TestClient
from backend import dreamina_capabilities as c, billing, billing_service
from backend.creation_contract import build_creation_contract
try:
    from backend.main import app
except ImportError:  # pragma: no cover - flat layout fallback
    from main import app

ROOT=Path(__file__).resolve().parent.parent

class CreationContractTest(unittest.TestCase):
    def test_generated_contract_matches_authoritative_backend(self):
        subprocess.run([sys.executable,str(ROOT/'scripts/export_creation_contract.py'),'--check'],check=True,cwd=ROOT,capture_output=True)

    def test_build_creation_contract_matches_export_script(self):
        if str(ROOT) not in sys.path:
            sys.path.insert(0, str(ROOT))
        from scripts.export_creation_contract import contract as export_contract
        self.assertEqual(build_creation_contract(), export_contract())

    def test_public_creation_contract_endpoint(self):
        client = TestClient(app)
        try:
            response = client.get('/creation-contract')
        finally:
            client.close()
        self.assertEqual(response.status_code, 200)
        self.assertIn('max-age=300', response.headers.get('cache-control', ''))
        payload = response.json()
        for key in ('version', 'imageModelOptions', 'videoModelSpecs', 'videoTaskModels', 'modelProviders',
                    'novel', 'arkPricing', 'minimaxPricing', 'zexiModels', 'zexiPricing'):
            self.assertIn(key, payload)
        self.assertEqual(payload, json.loads(json.dumps(build_creation_contract())))

    def test_every_task_model_resolution_and_duration_boundary_matches_frontend(self):
        samples=[]
        pricing=billing.default_generation_pricing()
        pricing_payload=pricing.model_dump()
        for task in c.TASK_TYPES:
            for model in c.task_models(task) or ('',):
                durations=c.task_duration_range(task,model)
                for resolution in c.task_resolutions(task,model):
                    for duration in ((durations[0]-1,durations[0],durations[1],durations[1]+1) if durations else (5,)):
                        count=2 if task in ('frames2video','multiframe2video') else 1 if task in ('image2image','image_upscale','image2video','multimodal2video') else 0
                        kwargs=dict(task_type=task,model=model,resolution=resolution,prompt='test',duration=duration,ratio='16:9' if c.task_ratios(task,model) else '',image_count=count)
                        if task=='multiframe2video': kwargs.update(transition_prompts=(),transition_durations=(3,))
                        try:
                            normalized=c.validate_generation_request_params(c.GenerationRequest(**kwargs)); valid=True
                            with patch.object(billing_service,'load_generation_pricing',return_value=pricing):
                                price=billing_service.calculate_generation_credit_cost(normalized)
                        except c.CapabilityError: valid=False; price=None
                        samples.append({'draft':{'taskType':task,'model':model,'resolution':resolution,'prompt':'test','duration':duration,'ratio':kwargs['ratio'],
                            'generateNum':1,'imageCount':count,'videoCount':0,'audioCount':0,'transitionPrompts':[],'transitionDurations':[3] if task=='multiframe2video' else []},'valid':valid,'price':price})
        source=("import {validateGenerationDraft,calculateTaskCreditCost} from './src/config/creation.js'; let input=''; "
            "for await(const c of process.stdin) input+=c; const data=JSON.parse(input); "
            "console.log(JSON.stringify(data.samples.map(s=>({valid:!validateGenerationDraft(s.draft),error:validateGenerationDraft(s.draft),price:calculateTaskCreditCost(s.draft,data.pricing)}))));")
        result=subprocess.run(['node','--input-type=module','-e',source],input=json.dumps({'samples':samples,'pricing':pricing_payload}),text=True,encoding='utf-8',capture_output=True,cwd=ROOT,check=True)
        actual=json.loads(result.stdout)
        for sample, answer in zip(samples,actual):
            with self.subTest(draft=sample['draft']):
                self.assertEqual(answer['valid'],sample['valid'],answer['error'])
                if sample['valid']: self.assertEqual(answer['price'],sample['price'])


class PerVideoContractTest(unittest.TestCase):
    def test_ark_quotes_with_reference_videos_and_ratios_match_frontend(self):
        samples=[]
        base_pricing=billing.default_generation_pricing()
        for model in ('ark_seedance2.0','ark_seedance2.0_fast','ark_seedance2.0_mini'):
            for resolution in c.task_resolutions('multimodal2video',model):
                for ratio in ('16:9','9:16','21:9','4:3'):
                    for durations in ((),(2.0,),(6.4,),(4.2,9.0),(15.0,)):
                        request=c.GenerationRequest(task_type='multimodal2video',model=model,resolution=resolution,prompt='test',duration=7,
                            ratio=ratio,image_count=1,video_count=len(durations),reference_video_durations=durations)
                        normalized=c.validate_generation_request_params(request)
                        with patch.object(billing_service,'load_generation_pricing',return_value=base_pricing):
                            price=billing_service.calculate_generation_credit_cost(normalized)
                        samples.append({'draft':{'taskType':'multimodal2video','model':model,'resolution':resolution,'prompt':'test','duration':7,'ratio':ratio,
                            'generateNum':1,'imageCount':1,'videoCount':len(durations),'audioCount':0,'referenceVideoDurations':list(durations),
                            'transitionPrompts':[],'transitionDurations':[]},'price':price})
        pricing={'arkCreditsPerYuan':18.35,'arkMinimumCredits':30}
        custom=billing.calculate_ark_credit_cost('ark_seedance2.0','1080p','1:1',11,7.5,credits_per_yuan=18.35,minimum_credits=30)
        source=("import {validateGenerationDraft,calculateTaskCreditCost,calculateArkCreditCost} from './src/config/creation.js'; let input=''; "
            "for await(const c of process.stdin) input+=c; const data=JSON.parse(input); "
            "console.log(JSON.stringify({samples:data.samples.map(s=>({error:validateGenerationDraft(s.draft),price:calculateTaskCreditCost(s.draft,data.basePricing)})),"
            "custom:calculateArkCreditCost('ark_seedance2.0','1080p','1:1',11,7.5,data.pricing)}));")
        result=subprocess.run(['node','--input-type=module','-e',source],input=json.dumps({'samples':samples,'basePricing':base_pricing.model_dump(),'pricing':pricing}),text=True,encoding='utf-8',capture_output=True,cwd=ROOT,check=True)
        actual=json.loads(result.stdout)
        self.assertEqual(actual['custom'],custom)
        for sample, answer in zip(samples,actual['samples']):
            with self.subTest(draft=sample['draft']):
                self.assertEqual(answer['error'],'')
                self.assertEqual(answer['price'],sample['price'])

    def test_minimax_quotes_with_videos_and_extra_images_match_frontend(self):
        samples=[]
        base_pricing=billing.default_generation_pricing()
        for model in c.MINIMAX_VIDEO_MODELS:
            for resolution in c.task_resolutions('multimodal2video',model):
                low,high=c.task_duration_range('multimodal2video',model)
                for duration in (low,high):
                    for durations in ((),(2.0,),(6.4,),(4.2,9.0)):
                        for images in (1,5,6,9):
                            request=c.GenerationRequest(task_type='multimodal2video',model=model,resolution=resolution,prompt='t',duration=duration,
                                ratio='16:9',image_count=images,video_count=len(durations),reference_video_durations=durations)
                            normalized=c.validate_generation_request_params(request)
                            with patch.object(billing_service,'load_generation_pricing',return_value=base_pricing):
                                price=billing_service.calculate_generation_credit_cost(normalized)
                            samples.append({'draft':{'taskType':'multimodal2video','model':model,'resolution':resolution,'prompt':'t','duration':duration,
                                'ratio':'16:9','generateNum':1,'imageCount':images,'videoCount':len(durations),'audioCount':0,
                                'referenceVideoDurations':list(durations),'transitionPrompts':[],'transitionDurations':[]},'price':price})
        custom=billing.calculate_minimax_credit_cost('minimax_h3_max','768p',9,3.5,4,credits_per_yuan=17.25,minimum_credits=12)
        source=("import {validateGenerationDraft,calculateTaskCreditCost,calculateMinimaxCreditCost} from './src/config/creation.js'; let input=''; "
            "for await(const c of process.stdin) input+=c; const data=JSON.parse(input); "
            "console.log(JSON.stringify({samples:data.samples.map(s=>({error:validateGenerationDraft(s.draft),price:calculateTaskCreditCost(s.draft,data.basePricing)})),"
            "custom:calculateMinimaxCreditCost('minimax_h3_max','768p',9,3.5,4,{minimaxCreditsPerYuan:17.25,minimaxMinimumCredits:12})}));")
        result=subprocess.run(['node','--input-type=module','-e',source],input=json.dumps({'samples':samples,'basePricing':base_pricing.model_dump()}),text=True,encoding='utf-8',capture_output=True,cwd=ROOT,check=True)
        actual=json.loads(result.stdout)
        self.assertEqual(actual['custom'],custom)
        for sample, answer in zip(samples,actual['samples']):
            with self.subTest(draft=sample['draft']):
                self.assertEqual(answer['error'],'')
                self.assertEqual(answer['price'],sample['price'])
