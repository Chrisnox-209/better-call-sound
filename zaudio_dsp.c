/* ZAudio Real-Time DSP Engine (LADSPA plugin)
 * - 10-band biquad EQ (31 Hz .. 16 kHz)
 * - Preamp, Bass Enhancer, Stereo Widener, Dynamic Compressor / Limiter (anti-explosions)
 * - Real-time 36-band FFT spectrum analyzer
 * - Zero-dropout live parameter updates via POSIX shared memory (/dev/shm/zaudio_dsp_state)
 */
#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

typedef float LADSPA_Data;
typedef int LADSPA_Properties;
typedef int LADSPA_PortDescriptor;
typedef int LADSPA_PortRangeHintDescriptor;
typedef void *LADSPA_Handle;

#define LADSPA_PROPERTY_HARD_RT_CAPABLE 0x4
#define LADSPA_PORT_INPUT   0x1
#define LADSPA_PORT_OUTPUT  0x2
#define LADSPA_PORT_AUDIO   0x8

typedef struct {
    LADSPA_PortRangeHintDescriptor HintDescriptor;
    LADSPA_Data LowerBound;
    LADSPA_Data UpperBound;
} LADSPA_PortRangeHint;

typedef struct _LADSPA_Descriptor {
    unsigned long UniqueID;
    const char *Label;
    LADSPA_Properties Properties;
    const char *Name;
    const char *Maker;
    const char *Copyright;
    unsigned long PortCount;
    const LADSPA_PortDescriptor *PortDescriptors;
    const char *const *PortNames;
    const LADSPA_PortRangeHint *PortRangeHints;
    void *ImplementationData;
    LADSPA_Handle (*instantiate)(const struct _LADSPA_Descriptor *Descriptor, unsigned long SampleRate);
    void (*connect_port)(LADSPA_Handle Instance, unsigned long Port, LADSPA_Data *DataLocation);
    void (*activate)(LADSPA_Handle Instance);
    void (*run)(LADSPA_Handle Instance, unsigned long SampleCount);
    void (*run_adding)(LADSPA_Handle Instance, unsigned long SampleCount);
    void (*set_run_adding_gain)(LADSPA_Handle Instance, LADSPA_Data Gain);
    void (*deactivate)(LADSPA_Handle Instance);
    void (*cleanup)(LADSPA_Handle Instance);
} LADSPA_Descriptor;

#define ZAUDIO_MAGIC 0x5A415544u
#define SHM_PATH "/dev/shm/zaudio_dsp_state"
#define NUM_BANDS 10
#define NUM_SPEC  36
#define FFT_N     1024

static const float BAND_FREQS[NUM_BANDS] = {
    31.0f, 63.0f, 125.0f, 250.0f, 500.0f,
    1000.0f, 2000.0f, 4000.0f, 8000.0f, 16000.0f
};

typedef struct {
    uint32_t magic;
    uint32_t version;
    int32_t  enabled;
    float    preamp_db;
    float    gains[NUM_BANDS];
    int32_t  bass_enhancer;
    int32_t  stereo_widener;
    int32_t  limiter;
    float    limiter_strength;
    float    spectrum[NUM_SPEC];
} ZAudioShared;

typedef struct {
    float b0, b1, b2, a1, a2;
    float z1L, z2L, z1R, z2R;
} Biquad;

typedef struct {
    float sr;
    LADSPA_Data *ports[4]; /* inL, inR, outL, outR */
    ZAudioShared *shm;
    int shm_fd;
    uint32_t last_ver;

    Biquad eq[NUM_BANDS];
    Biquad bass_bq;

    float preamp_lin;
    float comp_env;
    float wet_mix;

    /* FFT analyzer */
    float fft_buf[FFT_N];
    float fft_re[FFT_N];
    float fft_im[FFT_N];
    float hann[FFT_N];
    float spec_smooth[NUM_SPEC];
    int   fft_pos;
} DSP;

static void biquad_identity(Biquad *b) {
    b->b0 = 1.0f; b->b1 = 0.0f; b->b2 = 0.0f;
    b->a1 = 0.0f; b->a2 = 0.0f;
}

static void biquad_peaking(Biquad *b, float sr, float f0, float q, float db) {
    if (fabsf(db) < 0.05f || f0 >= sr * 0.48f) {
        biquad_identity(b);
        return;
    }
    float A = powf(10.0f, db / 40.0f);
    float w0 = 2.0f * (float)M_PI * f0 / sr;
    float cw = cosf(w0), sw = sinf(w0);
    float alpha = sw / (2.0f * q);
    float a0 = 1.0f + alpha / A;
    b->b0 = (1.0f + alpha * A) / a0;
    b->b1 = (-2.0f * cw) / a0;
    b->b2 = (1.0f - alpha * A) / a0;
    b->a1 = (-2.0f * cw) / a0;
    b->a2 = (1.0f - alpha / A) / a0;
}

static void biquad_lowshelf(Biquad *b, float sr, float f0, float q, float db) {
    if (fabsf(db) < 0.05f || f0 >= sr * 0.48f) {
        biquad_identity(b);
        return;
    }
    float A = powf(10.0f, db / 40.0f);
    float w0 = 2.0f * (float)M_PI * f0 / sr;
    float cw = cosf(w0), sw = sinf(w0);
    float alpha = sw / (2.0f * q);
    float sq = 2.0f * sqrtf(A) * alpha;
    float a0 = (A + 1.0f) + (A - 1.0f) * cw + sq;
    b->b0 = (A * ((A + 1.0f) - (A - 1.0f) * cw + sq)) / a0;
    b->b1 = (2.0f * A * ((A - 1.0f) - (A + 1.0f) * cw)) / a0;
    b->b2 = (A * ((A + 1.0f) - (A - 1.0f) * cw - sq)) / a0;
    b->a1 = (-2.0f * ((A - 1.0f) + (A + 1.0f) * cw)) / a0;
    b->a2 = ((A + 1.0f) + (A - 1.0f) * cw - sq) / a0;
}

static void biquad_highshelf(Biquad *b, float sr, float f0, float q, float db) {
    if (fabsf(db) < 0.05f || f0 >= sr * 0.48f) {
        biquad_identity(b);
        return;
    }
    float A = powf(10.0f, db / 40.0f);
    float w0 = 2.0f * (float)M_PI * f0 / sr;
    float cw = cosf(w0), sw = sinf(w0);
    float alpha = sw / (2.0f * q);
    float sq = 2.0f * sqrtf(A) * alpha;
    float a0 = (A + 1.0f) - (A - 1.0f) * cw + sq;
    b->b0 = (A * ((A + 1.0f) + (A - 1.0f) * cw + sq)) / a0;
    b->b1 = (-2.0f * A * ((A - 1.0f) + (A + 1.0f) * cw)) / a0;
    b->b2 = (A * ((A + 1.0f) + (A - 1.0f) * cw - sq)) / a0;
    b->a1 = (2.0f * ((A - 1.0f) - (A + 1.0f) * cw)) / a0;
    b->a2 = ((A + 1.0f) - (A - 1.0f) * cw - sq) / a0;
}

static inline void biquad_step(Biquad *b, float *l, float *r) {
    float xL = *l, xR = *r;
    float yL = b->b0 * xL + b->z1L;
    b->z1L = b->b1 * xL - b->a1 * yL + b->z2L;
    b->z2L = b->b2 * xL - b->a2 * yL;

    float yR = b->b0 * xR + b->z1R;
    b->z1R = b->b1 * xR - b->a1 * yR + b->z2R;
    b->z2R = b->b2 * xR - b->a2 * yR;

    *l = yL;
    *r = yR;
}

static void fft_radix2(float *re, float *im, int n) {
    int j = 0;
    for (int i = 0; i < n; i++) {
        if (i < j) {
            float tr = re[i]; re[i] = re[j]; re[j] = tr;
            float ti = im[i]; im[i] = im[j]; im[j] = ti;
        }
        int m = n >> 1;
        while (m >= 1 && j >= m) { j -= m; m >>= 1; }
        j += m;
    }
    for (int len = 2; len <= n; len <<= 1) {
        float ang = -2.0f * (float)M_PI / (float)len;
        float wlen_r = cosf(ang), wlen_i = sinf(ang);
        for (int i = 0; i < n; i += len) {
            float wr = 1.0f, wi = 0.0f;
            int half = len >> 1;
            for (int k = 0; k < half; k++) {
                int u = i + k, v = u + half;
                float vr = re[v] * wr - im[v] * wi;
                float vi = re[v] * wi + im[v] * wr;
                re[v] = re[u] - vr;
                im[v] = im[u] - vi;
                re[u] += vr;
                im[u] += vi;
                float nwr = wr * wlen_r - wi * wlen_i;
                wi = wr * wlen_i + wi * wlen_r;
                wr = nwr;
            }
        }
    }
}

static void update_spectrum(DSP *d) {
    for (int i = 0; i < FFT_N; i++) {
        d->fft_re[i] = d->fft_buf[i] * d->hann[i];
        d->fft_im[i] = 0.0f;
    }
    fft_radix2(d->fft_re, d->fft_im, FFT_N);

    float min_f = 28.0f, max_f = 16500.0f;
    float log_min = logf(min_f), log_max = logf(max_f);
    float bin_hz = d->sr / (float)FFT_N;
    int half = FFT_N / 2;

    for (int b = 0; b < NUM_SPEC; b++) {
        float f0 = expf(log_min + (log_max - log_min) * ((float)b / (float)NUM_SPEC));
        float f1 = expf(log_min + (log_max - log_min) * ((float)(b + 1) / (float)NUM_SPEC));
        int k0 = (int)(f0 / bin_hz);
        int k1 = (int)(f1 / bin_hz);
        if (k0 < 1) k0 = 1;
        if (k1 <= k0) k1 = k0 + 1;
        if (k1 > half - 1) k1 = half - 1;

        float peak = 0.0f;
        for (int k = k0; k < k1; k++) {
            float m = sqrtf(d->fft_re[k] * d->fft_re[k] + d->fft_im[k] * d->fft_im[k]) / (FFT_N * 0.25f);
            if (m > peak) peak = m;
        }
        float db = (peak > 1e-6f) ? 20.0f * log10f(peak) : -70.0f;
        float norm = (db + 62.0f) / 56.0f;
        if (norm < 0.0f) norm = 0.0f;
        if (norm > 1.0f) norm = 1.0f;

        if (norm > d->spec_smooth[b])
            d->spec_smooth[b] = 0.65f * norm + 0.35f * d->spec_smooth[b];
        else
            d->spec_smooth[b] = 0.22f * norm + 0.78f * d->spec_smooth[b];

        if (d->shm) d->shm->spectrum[b] = d->spec_smooth[b];
    }
}

static void sync_params(DSP *d) {
    if (!d->shm || d->shm->magic != ZAUDIO_MAGIC) return;
    uint32_t ver = d->shm->version;
    if (ver == d->last_ver) return;
    d->last_ver = ver;

    d->preamp_lin = powf(10.0f, d->shm->preamp_db / 20.0f);
    for (int i = 0; i < NUM_BANDS; i++) {
        float g = d->shm->gains[i];
        if (g < -15.0f) g = -15.0f;
        if (g > 15.0f) g = 15.0f;
        if (i == 0)
            biquad_lowshelf(&d->eq[i], d->sr, BAND_FREQS[i], 0.707f, g);
        else if (i == NUM_BANDS - 1)
            biquad_highshelf(&d->eq[i], d->sr, BAND_FREQS[i], 0.707f, g);
        else
            biquad_peaking(&d->eq[i], d->sr, BAND_FREQS[i], 1.41f, g);
    }
    if (d->shm->bass_enhancer)
        biquad_lowshelf(&d->bass_bq, d->sr, 85.0f, 0.75f, 4.5f);
    else
        biquad_identity(&d->bass_bq);
}

static LADSPA_Handle instantiate(const LADSPA_Descriptor *desc, unsigned long sr) {
    (void)desc;
    DSP *d = calloc(1, sizeof(DSP));
    if (!d) return NULL;
    d->sr = (float)sr;
    d->preamp_lin = 1.0f;
    d->wet_mix = 1.0f;
    d->last_ver = 0xFFFFFFFFu;
    for (int i = 0; i < NUM_BANDS; i++) biquad_identity(&d->eq[i]);
    biquad_identity(&d->bass_bq);
    for (int i = 0; i < FFT_N; i++)
        d->hann[i] = 0.5f * (1.0f - cosf(2.0f * (float)M_PI * (float)i / (float)(FFT_N - 1)));

    d->shm_fd = open(SHM_PATH, O_RDWR | O_CREAT, 0600);
    if (d->shm_fd >= 0) {
        if (ftruncate(d->shm_fd, sizeof(ZAudioShared)) == 0) {
            void *p = mmap(NULL, sizeof(ZAudioShared), PROT_READ | PROT_WRITE, MAP_SHARED, d->shm_fd, 0);
            if (p != MAP_FAILED) {
                d->shm = (ZAudioShared *)p;
                if (d->shm->magic != ZAUDIO_MAGIC) {
                    memset(d->shm, 0, sizeof(ZAudioShared));
                    d->shm->magic = ZAUDIO_MAGIC;
                    d->shm->enabled = 1;
                    d->shm->limiter = 1;
                    d->shm->limiter_strength = 0.70f;
                    d->shm->version = 1;
                }
            }
        }
    }
    sync_params(d);
    return d;
}

static void connect_port(LADSPA_Handle inst, unsigned long port, LADSPA_Data *data) {
    DSP *d = (DSP *)inst;
    if (port < 4) d->ports[port] = data;
}

static void activate(LADSPA_Handle inst) {
    DSP *d = (DSP *)inst;
    d->comp_env = 0.0f;
    d->fft_pos = 0;
    for (int i = 0; i < NUM_BANDS; i++)
        d->eq[i].z1L = d->eq[i].z2L = d->eq[i].z1R = d->eq[i].z2R = 0.0f;
    d->bass_bq.z1L = d->bass_bq.z2L = d->bass_bq.z1R = d->bass_bq.z2R = 0.0f;
}

static void run(LADSPA_Handle inst, unsigned long n) {
    DSP *d = (DSP *)inst;
    const float *inL = d->ports[0];
    const float *inR = d->ports[1];
    float *outL = d->ports[2];
    float *outR = d->ports[3];

    sync_params(d);

    int enabled = (d->shm && d->shm->magic == ZAUDIO_MAGIC) ? d->shm->enabled : 1;
    int widener = (d->shm && d->shm->magic == ZAUDIO_MAGIC) ? d->shm->stereo_widener : 0;
    int limiter = (d->shm && d->shm->magic == ZAUDIO_MAGIC) ? d->shm->limiter : 1;
    float k     = (d->shm && d->shm->magic == ZAUDIO_MAGIC) ? d->shm->limiter_strength : 0.70f;
    if (k < 0.0f) k = 0.0f;
    if (k > 1.0f) k = 1.0f;

    float target_wet = enabled ? 1.0f : 0.0f;
    float wet_step = 1.0f / (0.015f * d->sr);

    /* Compressor / Limiter parameters (anti-explosions) */
    float thresh_db = -14.0f - 18.0f * k;
    float ratio     = 2.0f + 5.0f * k;
    float makeup_db = 1.5f + 8.0f * k;
    float makeup_lin = powf(10.0f, makeup_db / 20.0f);
    float atk_coeff = expf(-1.0f / (0.006f * d->sr));
    float rel_coeff = expf(-1.0f / (0.220f * d->sr));
    float knee = 6.0f, half_knee = 3.0f;
    float env = d->comp_env;

    for (unsigned long i = 0; i < n; i++) {
        float dryL = inL[i];
        float dryR = inR[i];

        float l = dryL * d->preamp_lin;
        float r = dryR * d->preamp_lin;

        /* 10-band EQ */
        for (int b = 0; b < NUM_BANDS; b++)
            biquad_step(&d->eq[b], &l, &r);

        /* Bass Enhancer */
        biquad_step(&d->bass_bq, &l, &r);

        /* Stereo Widener (Mid/Side) */
        if (widener) {
            float m = 0.5f * (l + r);
            float s = 0.5f * (l - r) * 1.45f;
            l = m + s;
            r = m - s;
        }

        /* Dynamic Compressor + Soft Limiter (Anti-explosions Netflix) */
        if (limiter) {
            float peak = fmaxf(fabsf(l), fabsf(r));
            if (peak > env)
                env = atk_coeff * env + (1.0f - atk_coeff) * peak;
            else
                env = rel_coeff * env + (1.0f - rel_coeff) * peak;

            float env_db = (env > 1e-6f) ? 20.0f * log10f(env) : -120.0f;
            float over = env_db - thresh_db;
            float red_db = 0.0f;
            if (over > half_knee)
                red_db = over * (1.0f - 1.0f / ratio);
            else if (over > -half_knee) {
                float x = over + half_knee;
                red_db = (1.0f - 1.0f / ratio) * (x * x) / (2.0f * knee);
            }
            float g = powf(10.0f, -red_db / 20.0f) * makeup_lin;
            l *= g;
            r *= g;
        }

        /* Always protect output with soft brickwall limiter */
        if (l > 0.95f) l = 0.95f + 0.05f * tanhf((l - 0.95f) * 10.0f);
        else if (l < -0.95f) l = -0.95f + 0.05f * tanhf((l + 0.95f) * 10.0f);
        if (r > 0.95f) r = 0.95f + 0.05f * tanhf((r - 0.95f) * 10.0f);
        else if (r < -0.95f) r = -0.95f + 0.05f * tanhf((r + 0.95f) * 10.0f);

        /* Smooth click-free bypass crossfade */
        if (d->wet_mix < target_wet) {
            d->wet_mix += wet_step;
            if (d->wet_mix > target_wet) d->wet_mix = target_wet;
        } else if (d->wet_mix > target_wet) {
            d->wet_mix -= wet_step;
            if (d->wet_mix < target_wet) d->wet_mix = target_wet;
        }

        float w = d->wet_mix;
        float oL = dryL * (1.0f - w) + l * w;
        float oR = dryR * (1.0f - w) + r * w;
        outL[i] = oL;
        outR[i] = oR;

        /* Feed FFT spectrum buffer */
        d->fft_buf[d->fft_pos++] = 0.5f * (oL + oR);
        if (d->fft_pos >= FFT_N) {
            d->fft_pos = 0;
            update_spectrum(d);
        }
    }
    d->comp_env = env;
}

static void cleanup(LADSPA_Handle inst) {
    DSP *d = (DSP *)inst;
    if (d->shm) munmap(d->shm, sizeof(ZAudioShared));
    if (d->shm_fd >= 0) close(d->shm_fd);
    free(d);
}

static const LADSPA_PortDescriptor port_descs[4] = {
    LADSPA_PORT_INPUT  | LADSPA_PORT_AUDIO,
    LADSPA_PORT_INPUT  | LADSPA_PORT_AUDIO,
    LADSPA_PORT_OUTPUT | LADSPA_PORT_AUDIO,
    LADSPA_PORT_OUTPUT | LADSPA_PORT_AUDIO,
};

static const char *const port_names[4] = {
    "Left input",
    "Right input",
    "Left output",
    "Right output",
};

static const LADSPA_PortRangeHint port_hints[4] = {
    {0, 0.0f, 0.0f},
    {0, 0.0f, 0.0f},
    {0, 0.0f, 0.0f},
    {0, 0.0f, 0.0f},
};

static LADSPA_Descriptor descriptor = {
    .UniqueID = 984211,
    .Label = "zaudio_dsp",
    .Properties = LADSPA_PROPERTY_HARD_RT_CAPABLE,
    .Name = "ZAudio Real-Time EQ & Compressor",
    .Maker = "ZAudio",
    .Copyright = "MIT",
    .PortCount = 4,
    .PortDescriptors = port_descs,
    .PortNames = port_names,
    .PortRangeHints = port_hints,
    .ImplementationData = NULL,
    .instantiate = instantiate,
    .connect_port = connect_port,
    .activate = activate,
    .run = run,
    .run_adding = NULL,
    .set_run_adding_gain = NULL,
    .deactivate = NULL,
    .cleanup = cleanup,
};

const LADSPA_Descriptor *ladspa_descriptor(unsigned long index) {
    return (index == 0) ? &descriptor : NULL;
}
