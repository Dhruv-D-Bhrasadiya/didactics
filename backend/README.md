# LeetCode Video Explanation Agent (LangChain + Gemini + Manim + TTS)

Automated multi-agent pipeline that fetches a LeetCode problem, generates and locally validates multiple solution approaches, writes a teaching script, creates a beat-synchronized Manim storyboard, synthesizes voiceover, renders a video, and reviews the generated animation source and audio timing.

## Setup
1. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```
   *(Ensure `ffmpeg` and `texlive` / `dvisvgm` are installed on your system for Manim).*
2. Copy `.env.example` to `.env` and add your `GOOGLE_API_KEY`.
3. Run for any LeetCode problem (e.g., 142 in Python or Java):
   ```bash
   python main.py 142 --lang python
   ```

Each run writes its generated files (problem data, solution and test reports, teaching
script, storyboard, audio, review, Manim source, and rendered video/media) into its own
timestamped directory under `output`, for example
`output/lc_142_20261215_205011_123456`.

The test-case agent emits a standalone validation program for every solution approach.
These programs are compiled/run in bounded local subprocesses (10 seconds by default);
the pipeline retries failed solutions and records validation results. If the required
language runtime or compiler is unavailable, that validation is recorded as skipped.
This subprocess limit is not an operating-system security sandbox: only run this
pipeline in a trusted environment. The animation reviewer inspects the storyboard,
Manim source, audio manifest, and render log, not the rendered media itself.

Manim renders at high quality by default. Choose another quality or set a different
retry count with:

```bash
python main.py 142 --lang java --quality ql --max-retries 2
```
