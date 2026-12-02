// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

#include <jni.h>
#include <barry.h>
#include <array>
#include <charconv>
#include <cmath>
#include <cstdio>
#include <cstdint>
#include <iterator>
#include <memory>
#include <new>

static_assert(sizeof(BarryBarcode) == 42632 && alignof(BarryBarcode) == 8 &&
              offsetof(BarryBarcode, qr_info) == 13168 && offsetof(BarryBarcode, han_xin_info) == 17360);
static_assert(sizeof(BarryHanXinInfo) == 25268 && offsetof(BarryHanXinInfo, eci_controls) == 7860);
static_assert(sizeof(BarryQRInfo) == 40 && offsetof(BarryQRInfo, subtype) == 36);
static_assert(sizeof(BarrySymbologySelection) == 40 && alignof(BarrySymbologySelection) == 4 &&
              offsetof(BarrySymbologySelection, enabled) == 0 &&
              offsetof(BarrySymbologySelection, ean_upc_subtypes) == 4 &&
              offsetof(BarrySymbologySelection, supplement_policy) == 8 &&
              offsetof(BarrySymbologySelection, itf_subtypes) == 12 &&
              offsetof(BarrySymbologySelection, itf_min_length) == 16 &&
              offsetof(BarrySymbologySelection, itf_max_length) == 20 &&
              offsetof(BarrySymbologySelection, qr_subtypes) == 24 &&
              offsetof(BarrySymbologySelection, pdf417_subtypes) == 28 &&
              offsetof(BarrySymbologySelection, databar_subtypes) == 32 &&
              offsetof(BarrySymbologySelection, databar_read_linked_component) == 36);
static_assert(BARRY_QR_CODE == 10 && BARRY_PDF417 == 12 && BARRY_GS1_DATABAR == 16);

// One Java-confined owner holds all caller output storage for its lifetime.
// Recognition remains in the Prefab C ABI. Pixels are borrowed from a direct
// buffer for the synchronous call, never copied into a second native image.
struct Owner {
    BarryScanner* scanner = nullptr;
    std::array<BarryBarcode, 32> barcodes{};
    std::array<BarryRegion, 32> regions{};
    // Counted text and payload hex plus Han Xin's ordered ECI bank.
    std::array<char, 2 * (13056 + 7827) + 37 * 2176 + 512> json{};
    ~Owner() { if (scanner) barry_scanner_free(scanner); }
};

static void fail(JNIEnv* env, const char* message) {
    auto type = env->FindClass("java/lang/IllegalStateException");
    if (type) env->ThrowNew(type, message);
}

// Allocation and scanner construction precede every public-call timer. No C++
// allocation exception may cross JNI; failed construction leaves no live owner.
extern "C" JNIEXPORT jlong JNICALL
Java_org_barry_smoke_MainActivity_create(JNIEnv* env, jclass) {
    if (barry_abi_version() != 16 || barry_options_contract_version() != 6 ||
        barry_supported_symbologies() != 0xfee70) {
        fail(env, "C ABI/capability mismatch"); return 0;
    }
    const auto defaults = barry_symbology_selection_default();
    if (defaults.enabled != 0xfee70 || defaults.ean_upc_subtypes != 15 || defaults.supplement_policy != 0 ||
        defaults.itf_subtypes != 7 || defaults.itf_min_length != 0 || defaults.itf_max_length != -1 ||
        defaults.qr_subtypes != 7 || defaults.pdf417_subtypes != 3 || defaults.databar_subtypes != 127 ||
        defaults.databar_read_linked_component != 1) {
        fail(env, "C default selection mismatch"); return 0;
    }
    std::unique_ptr<Owner> owner(new (std::nothrow) Owner{});
    if (!owner) { fail(env, "C output allocation failed"); return 0; }
    owner->scanner = barry_scanner_new(0);
    if (!owner->scanner) { fail(env, "C owner allocation failed"); return 0; }
    return reinterpret_cast<jlong>(owner.release());
}

// Java calls destroy only after the final synchronous use. Native free drains
// the scanner before this owner's output arrays are released.
extern "C" JNIEXPORT void JNICALL
Java_org_barry_smoke_MainActivity_destroy(JNIEnv*, jclass, jlong handle) {
    delete reinterpret_cast<Owner*>(handle);
}

static bool valid_qr(const BarryQRInfo& q) {
    if (q.version < 1 || q.level < 0 || q.level > 4 || q.mask < 0 || q.mask > 7 ||
        q.corrected_codewords < 0) return false;
    switch (q.subtype) {
        case BARRY_QR_MODEL_1:
            return q.version <= 14 && q.level < 4 && q.corrected_codewords <= 396 && q.fnc1 == 0;
        case BARRY_QR_MODEL_2:
            return q.version <= 40 && q.level < 4 && q.corrected_codewords <= 3706;
        case BARRY_QR_MICRO_QR: {
            static constexpr int limits[][5] = {{-1, -1, -1, -1, 0}, {5, 6, -1, -1, -1},
                                                {6, 8, -1, -1, -1}, {8, 10, 14, -1, -1}};
            return q.version <= 4 && q.mask <= 3 && q.corrected_codewords <= limits[q.version - 1][q.level]
                && q.fnc1 == 0 && q.application_indicator == -1 && q.sequence_index == -1
                && q.sequence_count == 0 && q.sequence_parity == -1;
        }
        default: return false;
    }
}

static bool valid_pdf(const BarryPdf417Info& p) {
    if (p.has_text < 0 || p.has_text > 1 || p.rows < 3 || p.rows > 90 || p.columns < 1 ||
        p.columns > 30 || p.corrected_codewords < 0 || p.corrected_codewords > p.error_correction_codewords)
        return false;
    if (p.variant == 3) {
        static constexpr int rows[][11] = {
            {11, 14, 17, 20, 24, 28}, {8, 11, 14, 17, 20, 23, 26},
            {6, 8, 10, 12, 15, 20, 26, 32, 38, 44}, {4, 6, 8, 10, 12, 15, 20, 26, 32, 38, 44}};
        static constexpr int parity[][11] = {
            {7, 7, 7, 8, 8, 8}, {8, 9, 9, 10, 11, 13, 15},
            {12, 14, 16, 18, 21, 26, 32, 38, 44, 50}, {8, 12, 14, 16, 18, 21, 26, 32, 38, 44, 50}};
        if (p.columns > 4 || p.error_correction_level != -1) return false;
        for (size_t i = 0; i < std::size(rows[0]); ++i) {
            if (rows[p.columns - 1][i] == p.rows) return parity[p.columns - 1][i] == p.error_correction_codewords;
        }
        return false;
    }
    return (p.variant == 1 || p.variant == 2) && p.rows * p.columns <= 928 &&
        p.error_correction_level >= 0 && p.error_correction_level <= 8 &&
        p.error_correction_codewords == (2 << p.error_correction_level) &&
        p.rows * p.columns > p.error_correction_codewords + 1;
}

// Capacity is fixed before inference; an error is never retried with a larger
// buffer. entry=0/budget=0 retain the C API's own clock and unlimited semantics.
// Only the returned Java string owns a copy; no result retains input/scratch.
extern "C" JNIEXPORT jstring JNICALL
Java_org_barry_smoke_MainActivity_nativeProcess(JNIEnv* env, jclass, jlong handle,
    jobject image, jint width, jint height, jint stride, jint mask, jint policy,
    jint itf_subtypes, jint itf_minimum, jint itf_maximum, jint qr_subtypes,
    jint pdf_subtypes, jint databar_subtypes, jboolean locate, jdoubleArray supplied) {
    auto* owner = reinterpret_cast<Owner*>(handle);
    if (!owner || !image) { fail(env, "invalid C owner/image"); return nullptr; }
    const auto* pixels = static_cast<const uint8_t*>(env->GetDirectBufferAddress(image));
    const jlong capacity = env->GetDirectBufferCapacity(image);
    if (!pixels || capacity < 0) { fail(env, "image must be a direct buffer"); return nullptr; }
    size_t count = 0;
    uint8_t complete = 0;
    uint32_t stop = 0;
    double elapsed = 0, localization = 0;
    BarryExecutionInfo execution{};
    const auto formats = static_cast<uint32_t>(mask);
    const BarrySymbologySelection selection{formats, 15u, static_cast<uint32_t>(policy),
        static_cast<uint32_t>(itf_subtypes), itf_minimum, itf_maximum, static_cast<uint32_t>(qr_subtypes),
        static_cast<uint32_t>(pdf_subtypes), static_cast<uint32_t>(databar_subtypes)};
    int32_t status;
    if (locate) {
        status = barry_find_regions_gray(owner->scanner, pixels, static_cast<size_t>(capacity), width, height, stride,
            0, selection, 0, 32, owner->regions.data(), owner->regions.size(), &count, &complete, &stop, &elapsed, &execution);
    } else if (supplied) {
        BarryRegion region{};
        if (env->GetArrayLength(supplied) != 8) { fail(env, "supplied quadrilateral length"); return nullptr; }
        env->GetDoubleArrayRegion(supplied, 0, 8, region.corners);
        if (env->ExceptionCheck()) return nullptr;
        status = barry_decode_regions_gray(owner->scanner, pixels, static_cast<size_t>(capacity), width, height, stride,
            &region, 1, 0, selection, 0, owner->barcodes.data(), owner->barcodes.size(), &count, &complete, &stop,
            &elapsed, &localization, &execution);
    } else {
        status = barry_scan_gray(owner->scanner, pixels, static_cast<size_t>(capacity), width, height, stride,
            0, selection, 0, 32, owner->barcodes.data(), owner->barcodes.size(), &count, &complete, &stop, &elapsed,
            &localization, &execution);
    }
    if (formats & ~barry_supported_symbologies()) {
        if (status != BARRY_INVALID_ARGUMENT || count != 0) {
            fail(env, "C accepted unknown symbology bits"); return nullptr;
        }
        return env->NewStringUTF("{\"invalidMask\":true}");
    }
    if ((itf_subtypes & ~7) || itf_minimum < 0 || itf_maximum < -1 ||
        (itf_maximum >= 0 && itf_maximum < itf_minimum) || (qr_subtypes & ~7) ||
        (pdf_subtypes & ~3) || (databar_subtypes & ~127)) {
        if (status != BARRY_INVALID_ARGUMENT || count != 0) {
            fail(env, "C accepted invalid nested options"); return nullptr;
        }
        return env->NewStringUTF("{\"invalidSelection\":true}");
    }
    if (status != BARRY_OK || stop > 3 || complete != static_cast<uint8_t>(stop == 0) ||
        count > 32 || (!locate && count > 1) || !std::isfinite(elapsed) || elapsed < 0 ||
        (supplied && localization != 0)) {
        fail(env, "C operation failed or returned invalid output"); return nullptr;
    }
    int prefix = std::snprintf(owner->json.data(), owner->json.size(), "{\"count\":%zu", count);
    if (prefix < 0 || static_cast<size_t>(prefix) >= owner->json.size()) {
        fail(env, "C result serialization failed"); return nullptr;
    }
    size_t used = static_cast<size_t>(prefix);
    const auto append = [&](const char* format, auto... args) {
        const auto n = std::snprintf(owner->json.data() + used, owner->json.size() - used, format, args...);
        if (n < 0 || static_cast<size_t>(n) >= owner->json.size() - used) return false;
        used += static_cast<size_t>(n);
        return true;
    };
    const auto append_hex = [&](const uint8_t* bytes, size_t count_bytes) {
        static constexpr char hex[] = "0123456789abcdef";
        if (count_bytes > (owner->json.size() - used - 1) / 2) return false;
        for (size_t i = 0; i < count_bytes; ++i) {
            owner->json[used++] = hex[bytes[i] >> 4];
            owner->json[used++] = hex[bytes[i] & 15];
        }
        return true;
    };
    if (!locate && count != 0) {
        const auto& b = owner->barcodes[0];
        const auto& qr = b.qr_info;
        if (b.symbology == BARRY_QR_CODE) {
            static constexpr const char* subtypes[] = {"MODEL_1", "MODEL_2", "MICRO_QR"};
            static constexpr const char* levels[] = {"L", "M", "Q", "H", "DETECTION_ONLY"};
            if (b.votes != 1 || b.scanlines != 0 || !valid_qr(qr) || !(qr_subtypes & (1 << (qr.subtype - 1))) ||
                !append(",\"qr_subtype\":\"%s\",\"qr_version\":%d,\"qr_error\":\"%s\",\"qr_mask\":%d",
                        subtypes[qr.subtype - 1], qr.version, levels[qr.level], qr.mask)) {
                fail(env, "invalid C QR physical evidence"); return nullptr;
            }
        } else if (qr.subtype || qr.version || qr.level != -1 || qr.mask != -1 || qr.corrected_codewords ||
                   qr.fnc1 || qr.application_indicator != -1 || qr.sequence_index != -1 ||
                   qr.sequence_count || qr.sequence_parity != -1) {
            fail(env, "foreign record exposed C QR evidence"); return nullptr;
        }
        const uint8_t* payload = reinterpret_cast<const uint8_t*>(b.text);
        size_t length = b.text_length, limit = 8192;
        if (b.symbology == BARRY_DATA_MATRIX) {
            payload = b.dm_payload; length = b.dm_payload_length; limit = sizeof(b.dm_payload);
        } else if (const auto* pdf = barry_barcode_pdf417(&b)) {
            static constexpr const char* variants[] = {"full", "compact", "micro"};
            if (!valid_pdf(*pdf) || b.votes != 1 || b.scanlines != 0 || b.text_length >= sizeof b.text ||
                !(pdf_subtypes & (pdf->variant == 3 ? 2 : 1)) ||
                !append(",\"pdf417_subtype\":\"%s\",\"variant\":\"%s\",\"rows\":%d,\"columns\":%d,"
                        "\"hasText\":%s,\"textHex\":\"", pdf->variant == 3 ? "MICROPDF417" : "STANDARD",
                        variants[pdf->variant - 1], pdf->rows, pdf->columns, pdf->has_text ? "true" : "false") ||
                !append_hex(reinterpret_cast<const uint8_t*>(b.text), b.text_length) || !append("%s", "\"")) {
                fail(env, "invalid C PDF417 physical evidence"); return nullptr;
            }
            payload = pdf->payload; length = pdf->payload_length; limit = sizeof(pdf->payload);
        } else if (const auto* aztec = barry_barcode_aztec(&b)) {
            limit = sizeof(aztec->payload);
            length = aztec->payload_length;
            if (length > limit || aztec->sequence_id_length > limit - length ||
                aztec->compact > 1 || aztec->has_text > 1) {
                fail(env, "invalid counted Aztec record"); return nullptr;
            }
            payload = aztec->payload;
            prefix = std::snprintf(owner->json.data() + used, owner->json.size() - used,
                ",\"compact\":%s,\"layers\":%u,\"hasText\":%s",
                aztec->compact ? "true" : "false", aztec->layers, aztec->has_text ? "true" : "false");
            if (prefix < 0 || static_cast<size_t>(prefix) >= owner->json.size() - used) {
                fail(env, "C result serialization failed"); return nullptr;
            }
            used += static_cast<size_t>(prefix);
        } else if (b.symbology == BARRY_MAXICODE) {
            const auto* maxi = barry_barcode_maxicode(&b);
            if (!maxi) { fail(env, "invalid counted MaxiCode record"); return nullptr; }
            payload = maxi->payload; length = maxi->payload_length; limit = sizeof maxi->payload;
            const auto mode = maxi->mode, postal = maxi->postal_code_length;
            const auto index = maxi->sequence_index;
            const auto sequence = maxi->sequence_count;
            const auto carrier = [&](const uint8_t* chars, size_t n) {
                if (2 * n + 2 >= owner->json.size() - used) return false;
                owner->json[used++] = '"';
                for (size_t i = 0; i < n; ++i) {
                    if (chars[i] == '"') owner->json[used++] = '\\';
                    owner->json[used++] = static_cast<char>(chars[i]);
                }
                owner->json[used++] = '"';
                return true;
            };
            bool ok = append(",\"maxicode_info\":{\"mode\":%u,\"has_text\":%s,"
                "\"primary_corrected_codewords\":%u,\"secondary_corrected_codewords\":%u,"
                "\"sequence_index\":%d,\"sequence_count\":%u,",
                mode, maxi->has_text ? "true" : "false", maxi->primary_corrected_codewords,
                maxi->secondary_corrected_codewords, index, sequence);
            if (mode <= 3) {
                ok = ok && append("%s", "\"postal_code\":") &&
                    carrier(maxi->postal_code, postal) &&
                    append("%s", ",\"country_code\":") && carrier(maxi->country_code, 3) &&
                    append("%s", ",\"service_class\":") && carrier(maxi->service_class, 3);
            } else {
                ok = ok && append("%s", "\"postal_code\":null,\"country_code\":null,\"service_class\":null");
            }
            ok = ok && append("%s", ",\"eci_controls\":[");
            for (size_t i = 0; ok && i < maxi->eci_count; ++i) {
                const auto& eci = maxi->eci_controls[i];
                ok = append("%s[%u,%u]", i == 0 ? "" : ",", eci.offset, eci.assignment);
            }
            if (!ok || !append("%s", "]}")) {
                fail(env, "C MaxiCode result serialization failed"); return nullptr;
            }
        } else if (b.symbology == BARRY_DOTCODE) {
            const auto* dot = barry_barcode_dotcode(&b);
            if (!dot || b.votes != 1 || b.scanlines != 0 || b.text_length >= sizeof b.text) {
                fail(env, "invalid counted DotCode record"); return nullptr;
            }
            payload = dot->payload; length = dot->payload_length; limit = sizeof dot->payload;
            bool ok = append(",\"votes\":%u,\"scanlines\":%u,\"textHex\":\"", b.votes, b.scanlines)
                && append_hex(reinterpret_cast<const uint8_t*>(b.text), b.text_length)
                && append("\",\"dotcode_info\":{\"rows\":%u,\"columns\":%u,\"mask\":%u,"
                          "\"corrected_codewords\":%u,\"has_text\":%s,\"gs1\":%s,\"reader_programming\":%s,"
                          "\"macro_format\":", dot->rows, dot->columns, dot->mask, dot->corrected_codewords,
                          dot->has_text ? "true" : "false", dot->gs1 ? "true" : "false",
                          dot->reader_programming ? "true" : "false");
            ok = ok && (dot->macro_format[0] ? append("\"%c%c\"", dot->macro_format[0], dot->macro_format[1])
                                             : append("%s", "null"));
            ok = ok && append("%s", ",\"sequence_index\":")
                && (dot->sequence_index ? append("%u", dot->sequence_index) : append("%s", "null"))
                && append("%s", ",\"sequence_count\":")
                && (dot->sequence_count ? append("%u", dot->sequence_count) : append("%s", "null"))
                && append("%s", ",\"eci_controls\":[");
            for (size_t i = 0; ok && i < dot->eci_count; ++i) {
                const auto& eci = dot->eci_controls[i];
                ok = append("%s[%u,%u]", i ? "," : "", eci.offset, eci.assignment);
            }
            if (!ok || !append("%s", "]}")) {
                fail(env, "C DotCode result serialization failed"); return nullptr;
            }
        } else if (b.symbology == BARRY_HAN_XIN) {
            const auto* han = barry_barcode_han_xin(&b);
            if (!han) { fail(env, "invalid counted Han Xin record"); return nullptr; }
            payload = han->payload; length = han->payload_length; limit = sizeof han->payload;
            bool ok = append(",\"votes\":%u,\"scanlines\":%u,\"textHex\":\"", b.votes, b.scanlines)
                && append_hex(reinterpret_cast<const uint8_t*>(b.text), b.text_length)
                && append("\",\"han_xin_info\":{\"version\":%u,\"level\":%u,\"mask\":%u,"
                          "\"corrected_codewords\":%u,\"has_text\":%s,\"gs1\":%s,\"eci_controls\":[",
                          han->version, han->level, han->mask, han->corrected_codewords,
                          han->has_text ? "true" : "false", han->gs1 ? "true" : "false");
            for (size_t i = 0; ok && i < han->eci_count; ++i) {
                const auto& eci = han->eci_controls[i];
                ok = append("%s{\"offset\":%u,\"assignment\":%u}", i ? "," : "",
                            unsigned(eci.offset), eci.assignment);
            }
            if (!ok || !append("%s", "]}")) {
                fail(env, "C Han Xin result serialization failed"); return nullptr;
            }
        } else if (b.symbology == BARRY_GS1_DATABAR) {
            const auto* data = barry_barcode_data_bar(&b);
            static constexpr const char* layouts[] = {"OMNIDIRECTIONAL_OR_TRUNCATED", "STACKED",
                "STACKED_OMNIDIRECTIONAL", "LIMITED", "EXPANDED", "EXPANDED_STACKED", "STACKED_UNSPECIFIED"};
            static constexpr const char* linkages[] = {"STANDALONE", "LINKED_UNREAD", "CC_A", "CC_B"};
            if (!data || !data->layout || data->layout > std::size(layouts) ||
                data->linkage >= std::size(linkages) || data->packet_count > std::size(data->packets) ||
                data->packet_bytes_length > sizeof data->packet_bytes ||
                b.votes < 2 || b.votes > b.scanlines || b.scanlines > 21) {
                fail(env, "invalid counted GS1 DataBar record"); return nullptr;
            }
            bool ok = append(",\"votes\":%u,\"scanlines\":%u,\"data_bar_info\":{\"layout\":\"%s\","
                "\"data_rows\":%u,\"linkage\":\"%s\",\"primary_length\":%u,\"secondary_offset\":",
                b.votes, b.scanlines, layouts[data->layout - 1], unsigned(data->data_rows),
                linkages[data->linkage], unsigned(data->primary_length));
            ok = ok && (data->secondary_offset ? append("%u", unsigned(data->secondary_offset))
                                                : append("%s", "null"));
            ok = ok && append("%s", ",\"extra_packets\":[");
            for (size_t i = 0; ok && i < data->packet_count; ++i) {
                const auto& p = data->packets[i];
                ok = p.offset <= data->packet_bytes_length &&
                    p.length <= data->packet_bytes_length - p.offset &&
                    (p.identifier == BARRY_DATABAR_PACKET_E1 || p.identifier == BARRY_DATABAR_PACKET_E2) &&
                    append("%s{\"identifier\":\"]e%u\",\"bytes_hex\":\"", i ? "," : "", unsigned(p.identifier)) &&
                    append_hex(data->packet_bytes + p.offset, p.length) && append("%s", "\"}");
            }
            if (!ok || !append("%s", "]}")) {
                fail(env, "C GS1 DataBar result serialization failed"); return nullptr;
            }
        } else if (b.symbology == BARRY_EAN_UPC) {
            const auto* retail = barry_barcode_ean_upc(&b);
            if (!retail || retail->supplement_length > length ||
                !append(",\"retailSubtype\":%u,\"retailSupplementLength\":%u",
                        unsigned(retail->subtype), unsigned(retail->supplement_length))) {
                fail(env, "C EAN/UPC metadata is invalid"); return nullptr;
            }
        }
        const auto* itf = barry_barcode_itf(&b);
        if ((b.symbology == BARRY_ITF) != (itf != nullptr)) {
            fail(env, "wrong C ITF metadata tag"); return nullptr;
        }
        if (itf) {
            static constexpr const char* names[] = {"STANDARD", "IATA_2_OF_5", "ITF_14"};
            if (itf->subtype < 1 || itf->subtype > std::size(names) ||
                !(itf_subtypes & (1 << (itf->subtype - 1))) ||
                length < static_cast<size_t>(itf_minimum) ||
                (itf_maximum >= 0 && length > static_cast<size_t>(itf_maximum)) ||
                !append(",\"itf_info\":{\"subtype\":\"%s\"},\"votes\":%u,\"scanlines\":%u",
                        names[itf->subtype - 1], b.votes, b.scanlines)) {
                fail(env, "C ITF metadata is invalid or outside selection"); return nullptr;
            }
        } else if (!append("%s", ",\"itf_info\":null")) {
            fail(env, "C ITF result serialization failed"); return nullptr;
        }
        if (length > limit) { fail(env, "C payload exceeds its counted array"); return nullptr; }
        prefix = std::snprintf(owner->json.data() + used, owner->json.size() - used,
                               ",\"symbology\":%u,\"payloadHex\":\"", b.symbology);
        if (prefix < 0 || static_cast<size_t>(prefix) >= owner->json.size() - used) {
            fail(env, "C result serialization failed"); return nullptr;
        }
        used += static_cast<size_t>(prefix);
        if (!append_hex(payload, length)) {
            fail(env, "C payload serialization exceeds storage"); return nullptr;
        }
        owner->json[used++] = '"';
    }
    // The Java process can select a non-C numeric locale. to_chars formats the
    // finite double without allocation or changing the caller's thread locale.
    std::array<char, 64> elapsed_chars{};
    const auto formatted = std::to_chars(elapsed_chars.data(),
        elapsed_chars.data() + elapsed_chars.size(), elapsed);
    if (formatted.ec != std::errc{}) {
        fail(env, "C elapsed serialization exceeds storage"); return nullptr;
    }
    const int tail = std::snprintf(owner->json.data() + used, owner->json.size() - used,
        ",\"complete\":%s,\"stop\":%u,\"elapsedMs\":%.*s,\"participants\":%u}",
        complete ? "true" : "false", stop,
        static_cast<int>(formatted.ptr - elapsed_chars.data()), elapsed_chars.data(),
        execution.participants_used);
    if (tail < 0 || static_cast<size_t>(tail) >= owner->json.size() - used) {
        fail(env, "C result serialization exceeds storage"); return nullptr;
    }
    return env->NewStringUTF(owner->json.data());
}
