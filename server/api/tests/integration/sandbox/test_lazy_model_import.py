"""A production sandbox imports LiteLLM only when native model functionality needs it."""

import os
from contextlib import closing

import docker
import pytest

IMAGE = os.environ.get("NEXUS_TEST_SANDBOX_IMAGE", "nexus-sandbox-base:latest")


@pytest.mark.parametrize("consumer", ["native-model", "stream-chunk", "model-catalog"])
def test_production_image_imports_the_engine_and_builds_acp_agents_before_loading_litellm(consumer):
    code = """
import shutil
import sys
import nexus.agent_server.api
from nexus.sdk import LLM
from nexus.sdk.agent import ACPAgent

assert 'litellm' not in sys.modules
for executor, binary in (('claude-code', 'claude-agent-acp'), ('codex', 'codex-acp')):
    command = shutil.which(binary)
    assert command, binary
    ACPAgent(acp_server=executor, acp_command=[command])
    assert 'litellm' not in sys.modules, executor

if sys.argv[1] == 'native-model':
    model = LLM(model='openai/gpt-4o')
    assert model.model_info
elif sys.argv[1] == 'stream-chunk':
    from nexus.sdk import LLMStreamChunk
    from nexus.sdk.llm import LLMStreamChunk as llm_chunk
    from nexus.sdk.llm.streaming import LLMStreamChunk as streaming_chunk
    from litellm.types.utils import ModelResponseStream
    assert LLMStreamChunk is llm_chunk is streaming_chunk is ModelResponseStream
else:
    from nexus.sdk.llm import UNVERIFIED_MODELS_EXCLUDING_BEDROCK as exported
    from nexus.sdk.llm.utils.unverified_models import UNVERIFIED_MODELS_EXCLUDING_BEDROCK as catalog
    assert exported is catalog
    assert catalog and 'bedrock' not in catalog
assert 'litellm' in sys.modules
"""
    with closing(docker.from_env()) as daemon:
        daemon.containers.run(IMAGE, command=["python", "-c", code, consumer], network_disabled=True, remove=True)
