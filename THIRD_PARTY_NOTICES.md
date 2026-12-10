# Third-party notices

Digital Crate includes code adapted from the projects below. Each notice names the source, its licence and the
functions in this repository that use it.

## The stateless draw

- Source: `uzu/strudel` at commit `b9fb484`, `packages/pattern/signal.mjs` lines 247–275 (`_murmurHashFinalizer`,
  `_decorrelate`, `randAt`), and its seeded shuffle (`randrun`).
- Copyright: the project's contributors.
- Licence: GNU Affero General Public License, version 3 or later (the same licence as this project).
- Used in: `digitalcrate/static/slicetune.js` (the draw behind every pass, and the shuffle in `vary`) and its Python
  twin `digitalcrate/mix/slicetune.py` (`skip_draw`, `skip_vary`).

## Vary's keep-or-change rule

- Source: `pichenettes/eurorack` at commit `f4cfa76`, `marbles/random/random_sequence.h` lines 160–205, adapted.
- Copyright 2015 Emilie Gillet.
- Licence: MIT.
- Used in: `digitalcrate/static/slicetune.js` (`vary`) and `digitalcrate/mix/slicetune.py` (`skip_vary`).

```
Copyright 2015 Emilie Gillet.

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and associated
documentation files (the "Software"), to deal in the Software without restriction, including without limitation the
rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell copies of the Software, and to permit
persons to whom the Software is furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial portions of the
Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT NOT LIMITED TO THE
WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR
COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR
OTHERWISE, ARISING FROM, OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```
