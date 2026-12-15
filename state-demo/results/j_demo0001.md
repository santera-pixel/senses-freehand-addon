## Synopsis
A 40-minute recorded lecture on attention in transformer models, given to a small seminar room. The speaker starts from the limits of fixed-length context vectors, derives scaled dot-product attention on the whiteboard, extends it to multi-head attention, then finishes with a live walkthrough of a minimal PyTorch implementation.

## Timeline
- `[00:00]` Title slide: "Attention Is Still All You Need, Lecture 04", the speaker's name and the course code. He introduces the session and the three questions the lecture will answer.
- `[01:10]` Whiteboard: an encoder-decoder diagram with a single context vector. He argues that compressing a 30-word sentence into one vector loses word order.
- `[04:25]` On-screen slide: "Query · Key · Value" with the formula softmax(QKᵀ/√dₖ)V. He reads it aloud and explains why the dot product measures relevance.
- `[09:40]` Worked example: three words, hand-computed attention weights (0.62, 0.25, 0.13) written in a table on the slide.
- `[15:05]` Multi-head attention: eight coloured arrows from one token to its neighbours. He notes that each head learns a different relation, syntax, coreference, position.
- `[21:30]` Question from the audience about cost; he writes the O(n²) complexity on the board and compares a 512-token sentence to a 4k-token one.
- `[27:15]` Live code: a 30-line PyTorch implementation (`class SelfAttention`), typed on screen and run against a random tensor of shape 2×5×4.
- `[33:50]` Output matrix printed in the terminal, shapes annotated in red on screen. He explains masking briefly and shows the triangular mask.
- `[38:20]` Summary slide: "attention = learned, content-based lookup". Reading list and office hours.

## Key moments
- `[04:25]` The core formula appears and is derived from the intuition of a soft dictionary lookup.
- `[09:40]` Hand-worked attention weights make the softmax step concrete.
- `[27:15]` The minimal implementation ties the maths to code.

## Details
- People / speakers: one lecturer (male, glasses, dark jumper, named on the title slide); an audience member asks one question at `[21:30]`.
- On-screen text: title slide, the formula, the weight table, the code listing, the closing summary slide.
- Audio: clear speech; a faint projector fan; a door closes at `[12:05]`; no music.

## Uncertain
- The course code on the title slide is too small to read reliably.
- Two words in the audience question at `[21:30]` are unclear.