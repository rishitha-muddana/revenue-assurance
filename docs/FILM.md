# The video

`python film/make.py` renders `site/revenue-assurance.mp4` at 1920 × 1080 and 60 frames a second. It needs FFmpeg with libx264, the packages in `film/requirements.txt` and a copy of [Cinetic](https://github.com/Leonxlnx/cinetic). Set `CINETIC` to its `skills/cinetic-studio/scripts` folder. `python film/film.py still 6.6 28` draws stills at those seconds instead.

It's 48 seconds long and made for someone who has never heard of the project. It goes in this order: what it is, the problem, the check, the test and the result. The bar along the bottom shows where you are.

- **Words.** `film/script.py` holds every line, the pause after it and how fast it's spoken. The matching totals and the two hidden mistakes are the hardest part to understand, so that part is the slowest. `film/narrate.py` records the lines and saves their times.
- **Voice.** A computer voice from [Kokoro](https://github.com/thewh1teagle/kokoro-onnx), an open model.
- **Picture.** `film/film.py` draws each scene from the narration's times. The counts, times and totals come from `demo_data`, and it stops if they no longer match what the narrator says. The field of dots is the real test: one dot for each of the 100,000 requests, with the mistakes where they really were.
- **Slow motion.** The race between the two repairs plays about ten times slower than it was, at the measured speeds.
- **Sound.** `film/score.py` makes the music and effects. Nothing is sampled or licensed.

`docs/film.mp4` is a 720p copy. GitHub only plays videos that are attached through its editor, so the README embeds an upload of that file. The site uses the full version.
