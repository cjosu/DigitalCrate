// One Signalsmith Stretch following a time map: the input between two map points stretched to the output between
// them, the stretcher's state carried through (no cut, no restart), so a tone stays one tone across every point and a
// hit lands where the map says. Built on demand by mix/ssmap.py (clang++, macOS); loaded with ctypes.
#include <vector>
#include <algorithm>
#include "signalsmith-stretch.h"

extern "C" long ss_map(const float *in, int ch, long inLen, const long *pin, const long *pout, int n,
                       float *out, long outLen, double sr, int cheaper) {
    // in: ch rows of inLen samples; pin/pout: n map points, pin[0] = pout[0] = 0, both increasing, pin[n-1] <= inLen;
    // out: ch rows of outLen samples, outLen >= pout[n-1] + the output latency. Returns the output latency: the
    // aligned result is out[.., outLat : outLat + pout[n-1]] (the first outLat samples are the engine's warm-up).
    signalsmith::stretch::SignalsmithStretch<float> st;
    if (cheaper) st.presetCheaper(ch, (float)sr); else st.presetDefault(ch, (float)sr);
    const long inLat = st.inputLatency(), outLat = st.outputLatency();
    std::vector<const float *> ip(ch);
    std::vector<float *> op(ch);
    auto setIn = [&](long off) { for (int c = 0; c < ch; ++c) ip[c] = in + (long)c * inLen + off; };
    auto setOut = [&](long off) { for (int c = 0; c < ch; ++c) op[c] = out + (long)c * outLen + off; };
    if (n < 2) return outLat;
    // the input runs one input latency ahead of the output: the first inLat samples are consumed by a seek (no
    // output), then each map segment's input is read inLat later than the map says, and the first outLat output
    // samples are the warm-up the caller drops; so is the library's own aligned use
    long consumed = std::min<long>(inLat, inLen), produced = 0;
    setIn(0);
    st.seek(ip, (int)consumed, (double)(pin[1] - pin[0]) / (double)std::max<long>(1, pout[1] - pout[0]));
    for (int i = 0; i + 1 < n; ++i) {
        long inS = std::max<long>(0, std::min<long>(pin[i + 1] + inLat, inLen) - consumed);
        long outS = std::max<long>(0, std::min<long>(pout[i + 1], outLen) - produced);
        if (outS == 0) { consumed += inS; continue; }
        setIn(consumed); setOut(produced);
        st.process(ip, (int)inS, op, (int)outS);
        consumed += inS; produced += outS;
    }
    long tail = std::max<long>(0, std::min<long>(outLat, outLen - produced));
    setOut(produced);
    st.flush(op, (int)tail);
    return outLat;
}
