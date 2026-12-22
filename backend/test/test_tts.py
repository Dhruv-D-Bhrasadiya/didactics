from pathlib import Path
from backend.services.gtts import synthesize_scene_audio

with open('agent_3_output.json', 'r', encoding='utf-8') as f:
    agent_3_output = f.read()

audio_manifest = synthesize_scene_audio(agent_3_output, Path("/content/audio/"))