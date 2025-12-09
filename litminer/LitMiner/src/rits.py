# This file is originally from: https://github.ibm.com/generative-computing/mellea-ibm
from __future__ import annotations
import dataclasses
import os
from dotenv import load_dotenv
from typing import Optional
from pathlib import Path

# Load .env from the root directory
env_path = Path(__file__).resolve().parents[2] / '.env'
load_dotenv(dotenv_path=env_path)


from mellea.backends.openai import OpenAIBackend

class RITSBackend(OpenAIBackend):
    def __init__(
        self,
        model_name: str | RITSModelIdentifier,
        endpoint: Optional[str] = None,
        api_key: Optional[str] = None,
        **kwargs,
    ):
        if isinstance(model_name, RITSModelIdentifier):
            self.model_name = model_name.model_name
            self.endpoint = model_name.endpoint
        else:
            assert endpoint is not None, "Endpoint is required."
            isinstance(model_name, str), "model name must be a string."
            self.model_name = model_name
            self.endpoint = endpoint
        self._api_key = os.environ["RITS_API_KEY"] if not api_key else api_key
        super().__init__(
            model_id=self.model_name,
            base_url=self.endpoint + "/v1",
            api_key=self._api_key,
            default_headers={"RITS_API_KEY": self._api_key},
            **kwargs,
        )


@dataclasses.dataclass(frozen=True)
class RITSModelIdentifier:
    endpoint: str
    model_name: str


class RITS:
    GRANITE_3_3_8B = RITSModelIdentifier(
        endpoint="https://inference-3scale-apicast-production.apps.rits.fmaas.res.ibm.com/granite-3-3-8b-instruct",
        model_name="ibm-granite/granite-3.3-8b-instruct",
    )

    LLAMA_3_3_70B = RITSModelIdentifier(
        endpoint="https://inference-3scale-apicast-production.apps.rits.fmaas.res.ibm.com/llama-3-3-70b-instruct",
        model_name="meta-llama/llama-3-3-70b-instruct",
    )

    QWEN_2_5_72B = RITSModelIdentifier(
        endpoint="https://inference-3scale-apicast-production.apps.rits.fmaas.res.ibm.com/qwen2-5-72b-instruct",
        model_name="Qwen/Qwen2.5-72B-Instruct",
    )
    
    GPT_OSS_20B = RITSModelIdentifier(
        endpoint="https://inference-3scale-apicast-production.apps.rits.fmaas.res.ibm.com/gpt-oss-20b",
        model_name="openai/gpt-oss-20b",
    )
    
    DEEPSEEK_V3 = RITSModelIdentifier(
        endpoint="https://inference-3scale-apicast-production.apps.rits.fmaas.res.ibm.com/deepseek-v3-h200",
        model_name="deepseek-ai/DeepSeek-V3",
    )
    
    GRANITE_4_H_SMALL = RITSModelIdentifier(
        endpoint="https://inference-3scale-apicast-production.apps.rits.fmaas.res.ibm.com/granite-4-h-small",
        model_name="ibm-granite/granite-4.0-h-small",
    )
    
    GRANITE_4_H_TINY = RITSModelIdentifier(
        endpoint="https://inference-3scale-apicast-production.apps.rits.fmaas.res.ibm.com/granite-4-h-tiny",
        model_name="ibm-granite/granite-4.0-h-tiny",
    )