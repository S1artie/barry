// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
/**
 * @file
 * C++ consumes the same ABI16 C functions and native algorithm as C. RAII only
 * manages scanner destruction; it adds no decoder or alternate recognition path.
 * Raw grayscale pixels stay alive across synchronous calls. Separate output
 * vectors intentionally retain independent snapshots across scratch reuse and close.
 */
#include "barry.h"
#include <algorithm>
#include <array>
#include <cstddef>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <fstream>
#include <iostream>
#include <limits>
#include <memory>
#include <stdexcept>
#include <string>
#include <string_view>
#include <vector>

#ifdef _WIN32
#include <filesystem>
using ArgChar=wchar_t;
#define ARG(s) L##s
#define smoke_main wmain
#else
using ArgChar=char;
#define ARG(s) s
#define smoke_main main
#endif
using ArgView=std::basic_string_view<ArgChar>;

// Usage: barry-cpp-smoke [--participants N] [FIXTURE_FLAG]
//        WIDTH HEIGHT STRIDE NORMALIZED_RAW_PATH
// Default fixture: EAN-13 4006381333931. The supplemented fixture adds 05 to the same
// primary. Other fixtures: ISO/IEC 24723 Limited CC-A, DotCode BARRY42 and DotCode
// opaque 00ff4100, and IATA 2 of 5 with leading-zero digits 00123.
enum class Fixture { ean, ean_supplement, data_bar, dotcode, dotcode_binary, itf_iata,
                    qr_micro, pdf_compact, data_bar_omni, han_xin_utf8 };

static_assert(sizeof(BarrySymbologySelection)==40 && alignof(BarrySymbologySelection)==4
    && offsetof(BarrySymbologySelection,enabled)==0 && offsetof(BarrySymbologySelection,ean_upc_subtypes)==4
    && offsetof(BarrySymbologySelection,supplement_policy)==8 && offsetof(BarrySymbologySelection,itf_subtypes)==12
    && offsetof(BarrySymbologySelection,itf_min_length)==16 && offsetof(BarrySymbologySelection,itf_max_length)==20
    && offsetof(BarrySymbologySelection,qr_subtypes)==24 && offsetof(BarrySymbologySelection,pdf417_subtypes)==28
    && offsetof(BarrySymbologySelection,databar_subtypes)==32
    && offsetof(BarrySymbologySelection,databar_read_linked_component)==36);
static_assert(sizeof(BarryItfInfo)==1 && offsetof(BarryItfInfo,subtype)==0);
static_assert(sizeof(BarryQRInfo)==40 && offsetof(BarryQRInfo,subtype)==36);
static_assert(BARRY_QR_CODE==10 && BARRY_PDF417==12 && BARRY_GS1_DATABAR==16);
#if UINTPTR_MAX == UINT64_MAX
static_assert(sizeof(BarryBarcode)==42632 && alignof(BarryBarcode)==8
    && offsetof(BarryBarcode,qr_info)==13168 && offsetof(BarryBarcode,han_xin_info)==17360);
static_assert(sizeof(BarryHanXinInfo)==25268 && offsetof(BarryHanXinInfo,eci_controls)==7860);
#endif
/** Turn failed smoke invariants into the single diagnostic/exit path in main. */
static void require(bool condition, const char *message) {
    if (!condition) throw std::runtime_error(message);
}
/** Parse decimal dimensions without accepting a sign or empty input. */
static std::uint64_t number(const ArgChar *value) {
    require(*value != 0, "empty dimension");
    std::uint64_t result=0;
    for (; *value; ++value) {
        require(*value>='0' && *value<='9', "invalid dimension");
        const auto digit=static_cast<unsigned>(*value-'0');
        require(result<=(UINT64_MAX-digit)/10, "dimension overflow");
        result=result*10+digit;
    }
    return result;
}
/** Noncryptographic byte fingerprint used solely to detect consumer-buffer writes. */
static std::uint64_t fingerprint(const std::uint8_t *bytes, std::size_t length) {
    std::uint64_t result=14695981039346656037ULL;
    for (std::size_t i=0; i<length; ++i) result=(result ^ bytes[i])*1099511628211ULL;
    return result;
}
/** Check exact typed counted bytes and finite geometry against independent truth. */
static void expected(const BarryBarcode &barcode, Fixture fixture) {
    static constexpr char ean[]="4006381333931";
    static constexpr char ean_supplement[]="400638133393105";
    static constexpr char data_bar[]="01131123456789061701061510A123456";
    static constexpr char dotcode[]="BARRY42";
    static constexpr char iata[]="00123";
    static constexpr std::uint8_t binary[]={0,255,'A',0};
    const bool omni=fixture==Fixture::data_bar_omni;
    const bool is_data_bar=fixture==Fixture::data_bar || omni, is_binary=fixture==Fixture::dotcode_binary;
    const bool is_dotcode=fixture==Fixture::dotcode || is_binary;
    const bool supplemented=fixture==Fixture::ean_supplement, is_iata=fixture==Fixture::itf_iata;
    const bool is_qr=fixture==Fixture::qr_micro, is_pdf=fixture==Fixture::pdf_compact;
    const bool is_han=fixture==Fixture::han_xin_utf8;
    const std::string_view text=omni ? "0113112345678906" : is_data_bar ? data_bar : is_binary ? ""
        : is_dotcode ? dotcode : is_iata ? iata : is_qr ? "12345" : is_pdf ? "BARRY-417"
        : is_han ? "\xe6\xb1\x89\xc3\xa9" : supplemented ? ean_supplement : ean;
    require(barcode.symbology==(is_data_bar ? BARRY_GS1_DATABAR : is_dotcode ? BARRY_DOTCODE
        : is_iata ? BARRY_ITF : is_qr ? BARRY_QR_CODE : is_pdf ? BARRY_PDF417
        : is_han ? BARRY_HAN_XIN : BARRY_EAN_UPC)
            && barcode.text_length==text.size() && std::memcmp(barcode.text,text.data(),text.size())==0,
            "typed payload mismatch");
    const auto &qr=barcode.qr_info;
    require(qr.subtype==(is_qr ? BARRY_QR_MICRO_QR : 0) && qr.version==(is_qr ? 1 : 0)
            && qr.level==(is_qr ? 4 : -1) && qr.mask==(is_qr ? 0 : -1)
            && qr.corrected_codewords==0 && qr.fnc1==0 && qr.application_indicator==-1
            && qr.sequence_index==-1 && qr.sequence_count==0 && qr.sequence_parity==-1,
            "Micro QR M1 or absent QR metadata mismatch");
    const auto *pdf=barry_barcode_pdf417(&barcode);
    require(is_pdf ? pdf && pdf->variant==2 && pdf->rows==6 && pdf->columns==5 && pdf->has_text==1
                && pdf->error_correction_level==2 && pdf->error_correction_codewords==8
                && pdf->corrected_codewords==0 && pdf->payload_length==text.size()
                && std::memcmp(pdf->payload,text.data(),text.size())==0 : !pdf,
            "Compact PDF417 or absent PDF metadata mismatch");
    const auto *dot=barry_barcode_dotcode(&barcode);
    if(is_dotcode) {
        const auto *payload=is_binary ? binary : reinterpret_cast<const std::uint8_t *>(dotcode);
        const auto byte_count=is_binary ? sizeof(binary) : sizeof(dotcode)-1;
        require(dot && dot->has_text==!is_binary && dot->payload_length==byte_count
                && std::memcmp(dot->payload,payload,byte_count)==0
                && dot->eci_count==(is_binary ? 1u : 0u)
                && (!is_binary || (dot->eci_controls[0].offset==0 && dot->eci_controls[0].assignment==899))
                && dot->rows==(is_binary ? 17u : 13u) && dot->columns==(is_binary ? 20u : 22u)
                && dot->mask==(is_binary ? 3u : 1u)
                && !dot->gs1 && !dot->reader_programming && !dot->macro_format[0]
                && !dot->sequence_index && !dot->sequence_count, "DotCode metadata mismatch");
    } else {
        require(!dot, "foreign record exposed DotCode metadata");
    }
    const auto *details=barry_barcode_data_bar(&barcode);
    if(is_data_bar) {
        require(details && details->layout==(omni ? BARRY_DATABAR_OMNIDIRECTIONAL_OR_TRUNCATED : BARRY_DATABAR_LIMITED)
                && details->data_rows==1 && details->linkage==(omni ? BARRY_DATABAR_STANDALONE : BARRY_DATABAR_CC_A)
                && details->primary_length==16 && details->secondary_offset==(omni ? 0 : 16)
                && details->packet_count==0, "DataBar metadata mismatch");
    } else {
        require(!details, "foreign record exposed DataBar metadata");
    }
    const auto *retail=barry_barcode_ean_upc(&barcode);
    if(barcode.symbology==BARRY_EAN_UPC) {
        require(retail && retail->subtype==BARRY_EAN_UPC_EAN_13
                && retail->supplement_length==(supplemented ? 2 : 0), "EAN/UPC metadata mismatch");
    } else {
        require(!retail, "foreign record exposed EAN/UPC metadata");
    }
    const auto *itf=barry_barcode_itf(&barcode);
    require(is_iata ? itf && itf->subtype==BARRY_ITF_IATA_2_OF_5 : !itf, "ITF metadata mismatch");
    const auto *han=barry_barcode_han_xin(&barcode);
    require(is_han ? han && han->has_text==1 && han->payload_length==text.size()
        && !std::memcmp(han->payload,text.data(),text.size()) && han->version==4 && han->level==4
        && han->mask==3 && !han->gs1 && !han->corrected_codewords && han->eci_count==1
        && han->eci_controls[0].offset==0 && han->eci_controls[0].assignment==26 : !han,
        "Han Xin profile metadata mismatch");
    require((is_dotcode || is_qr || is_pdf || is_han) ? barcode.votes==1 && barcode.scanlines==0 :
            barcode.votes>=2 && barcode.votes<=barcode.scanlines && barcode.scanlines<=21, "invalid physical evidence");
    for (double coordinate:barcode.corners) require(std::isfinite(coordinate), "nonfinite geometry");
    require(std::isfinite(barcode.fit_error) && barcode.fit_error>=0, "invalid fit residual");
}
/** Exercise preflight, full scan, geometry-only/supplied paths, expiry and close.
 * The 31-slot request must report the configured 32-slot requirement without
 * touching records. The following successful call is the only scan for that
 * allocation, rather than a speculative scan followed by capacity growth.
 */
#ifdef _WIN32
extern "C"
#endif
int smoke_main(int argc, ArgChar **argv) {
    try {
        std::uint32_t participants=0;
        if(argc>1 && ArgView(argv[1])==ARG("--participants")) {
            require(argc>=3,"missing participant allocation");
            const auto value=number(argv[2]);require(value<=UINT32_MAX,"participant overflow");
            participants=static_cast<std::uint32_t>(value);argc-=2;argv+=2;
        }
        Fixture fixture=Fixture::ean;
        if(argc>1) {
            const ArgView flag(argv[1]);
            if(flag==ARG("--ean-upc-supplement"))fixture=Fixture::ean_supplement;
            else if(flag==ARG("--databar"))fixture=Fixture::data_bar;
            else if(flag==ARG("--dotcode"))fixture=Fixture::dotcode;
            else if(flag==ARG("--dotcode-binary"))fixture=Fixture::dotcode_binary;
            else if(flag==ARG("--itf-iata"))fixture=Fixture::itf_iata;
            else if(flag==ARG("--qr-micro"))fixture=Fixture::qr_micro;
            else if(flag==ARG("--pdf417-compact"))fixture=Fixture::pdf_compact;
            else if(flag==ARG("--databar-omnidirectional"))fixture=Fixture::data_bar_omni;
            else if(flag==ARG("--han-xin-utf8"))fixture=Fixture::han_xin_utf8;
            if(fixture!=Fixture::ean){--argc;++argv;}
        }
        const bool omni=fixture==Fixture::data_bar_omni;
        const bool data_bar_fixture=fixture==Fixture::data_bar || omni, binary=fixture==Fixture::dotcode_binary;
        const bool qr_fixture=fixture==Fixture::qr_micro, pdf_fixture=fixture==Fixture::pdf_compact;
        const bool dotcode_fixture=fixture==Fixture::dotcode || binary;
        const bool supplemented=fixture==Fixture::ean_supplement, iata_fixture=fixture==Fixture::itf_iata;
        const bool han_fixture=fixture==Fixture::han_xin_utf8;
        require(argc==5,"usage: barry-cpp-smoke [--participants N] [--ean-upc-supplement|--databar|--dotcode|--dotcode-binary|--itf-iata|--qr-micro|--pdf417-compact|--databar-omnidirectional|--han-xin-utf8] WIDTH HEIGHT STRIDE NORMALIZED_RAW_PATH");
        const auto w=number(argv[1]), h=number(argv[2]), row=number(argv[3]);
        require(w<=UINT32_MAX && h<=UINT32_MAX && row<=SIZE_MAX,"dimension overflow");
        const auto width=static_cast<std::uint32_t>(w), height=static_cast<std::uint32_t>(h);
        const auto stride=static_cast<std::size_t>(row);
        const auto formats=barry_supported_symbologies();
        const auto abi=barry_abi_version();
        require(abi==16 && barry_options_contract_version()==6 && formats==0xfee70,"Barry ABI16/options6/all13 required");
        const auto defaults=barry_symbology_selection_default();
        require(defaults.enabled==formats && defaults.ean_upc_subtypes==0xf
                && defaults.supplement_policy==BARRY_EAN_UPC_IGNORE && defaults.itf_subtypes==7
                && defaults.itf_min_length==0 && defaults.itf_max_length==-1
                && defaults.qr_subtypes==7 && defaults.pdf417_subtypes==3 && defaults.databar_subtypes==127
                && defaults.databar_read_linked_component==1,
                "invalid selection defaults");
        auto all=defaults;
        if(supplemented)all.supplement_policy=BARRY_EAN_UPC_REQUIRE_2;
        // A named IATA fixture carries three nondefault words through all three
        // real C calls, including the pointers which follow the by-value struct.
        if(iata_fixture) {
            all.itf_subtypes=1u<<(BARRY_ITF_IATA_2_OF_5-1);
            all.itf_min_length=5;
            all.itf_max_length=5;
        }
        if(qr_fixture)all.qr_subtypes=1u<<(BARRY_QR_MICRO_QR-1);
        if(pdf_fixture)all.pdf417_subtypes=1u<<(BARRY_PDF417_STANDARD-1);
        if(omni)all.databar_subtypes=1u<<(BARRY_DATABAR_SUBTYPE_OMNIDIRECTIONAL-1);
#ifdef _WIN32
        std::ifstream file(std::filesystem::path(argv[4]),std::ios::binary|std::ios::ate);
#else
        std::ifstream file(argv[4],std::ios::binary|std::ios::ate);
#endif
        require(static_cast<bool>(file),"cannot open normalized pixels");
        const auto end=file.tellg();
        require(end>0 && static_cast<std::uintmax_t>(end)<=SIZE_MAX
                && static_cast<std::uintmax_t>(end)<=static_cast<std::uintmax_t>(std::numeric_limits<std::streamsize>::max()),"invalid raw extent");
        const auto length=static_cast<std::size_t>(end);
        std::unique_ptr<std::uint8_t[]> pixels(new std::uint8_t[length]);
        file.seekg(0); file.read(reinterpret_cast<char *>(pixels.get()),static_cast<std::streamsize>(length));
        require(static_cast<bool>(file),"short raw input");
        const auto original=fingerprint(pixels.get(),length);
        std::unique_ptr<BarryScanner,decltype(&barry_scanner_free)> scanner(barry_scanner_new(participants),barry_scanner_free);
        require(scanner!=nullptr,"scanner construction failed");
        std::vector<BarryBarcode> first(32), work(32);
        std::vector<BarryRegion> regions(32);
        std::size_t count=9;
        std::uint8_t complete=9;
        std::uint32_t stop=9;
        double elapsed=9, localization=9;
        BarryExecutionInfo execution{};
        std::memset(work.data(),0xa5,work.size()*sizeof(BarryBarcode));
        const auto untouched=fingerprint(reinterpret_cast<const std::uint8_t *>(work.data()),work.size()*sizeof(BarryBarcode));
        auto status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,0,all,0,32,
                work.data(),31,&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_OUTPUT_TOO_SMALL && count==32 && complete==0 && stop==0
                && elapsed==0 && localization==0,"capacity preflight failed");
        require(fingerprint(reinterpret_cast<const std::uint8_t *>(work.data()),work.size()*sizeof(BarryBarcode))==untouched,"capacity error wrote records");
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,0,all,0,32,
                first.data(),first.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_OK && count==1 && complete==1 && stop==BARRY_LOCALIZATION_COMPLETE,"full scan did not finish");
        expected(first[0],fixture);
        std::array<double,8> retained;
        std::copy(std::begin(first[0].corners),std::end(first[0].corners),retained.begin());
        const double full_elapsed=elapsed;
        // A valid 1-ms duration is finite, never the zero/unlimited sentinel.
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,1,all,0,32,
                work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_OK && (data_bar_fixture || count==0)
                && complete==0 && stop==BARRY_LOCALIZATION_DEADLINE,"1ms expiry failed");
        status=barry_find_regions_gray(scanner.get(),pixels.get(),length,width,height,stride,0,all,0,32,
                regions.data(),regions.size(),&count,&complete,&stop,&elapsed,&execution);
        require(status==BARRY_OK && count>0 && complete==1 && stop==BARRY_LOCALIZATION_COMPLETE,"localization did not finish");
        const auto region_count=count;
        for (std::size_t i=0; i<region_count; ++i) {
            for (double coordinate:regions[i].corners) require(std::isfinite(coordinate),"invalid localization corners");
            // Supplied bounds are deliberately nonsense: only corners are input.
            regions[i].left=regions[i].top=regions[i].right=regions[i].bottom=UINT32_MAX;
        }
        status=barry_decode_regions_gray(scanner.get(),pixels.get(),length,width,height,stride,
                regions.data(),region_count,0,all,0,work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_OK && count==1 && complete==1 && localization==0,"supplied decode did not finish");
        expected(work[0],fixture);
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,1001,all,0,32,
                work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_OK && count==1,"budget above 1000 rejected");
        expected(work[0],fixture);
        // Empty selection is a successful no-search operation even with a huge
        // finite duration; unknown bits below are a nonpoisoning argument error.
        auto none=defaults;
        none.enabled=0;
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,UINT64_MAX,none,0,32,
                work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_OK && count==0 && complete==1,"empty set searched");
        auto excluded_selection=defaults;
        excluded_selection.enabled=dotcode_fixture ? 0xee70 : data_bar_fixture ? 0x6e70
            : han_fixture ? 0x7ee70 : pdf_fixture ? 0x200 : 0x800;
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,1001,excluded_selection,0,32,
                work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        if(data_bar_fixture || dotcode_fixture) {
            const auto excluded=dotcode_fixture ? BARRY_DOTCODE : BARRY_GS1_DATABAR;
            require(status==BARRY_OK && count<=work.size()
                    && std::none_of(work.begin(),work.begin()+count,[excluded](const BarryBarcode &b){return b.symbology==excluded;}),
                    "selection included the excluded format");
        } else {
            require(status==BARRY_OK && count==0,"selection decoded an unrequested format");
        }
        auto unknown=defaults;
        unknown.enabled=0x1f8000;
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,1001,unknown,0,32,
                work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_INVALID_ARGUMENT && count==0,"unknown mask accepted");
        auto retired=defaults;
        retired.enabled=0x1ffff;
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,1001,retired,0,32,
                work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_INVALID_ARGUMENT && count==0,"retired mask accepted");
        retired.enabled=0x3fff0;
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,1001,retired,0,32,
                work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_INVALID_ARGUMENT && count==0,"ABI12 all mask accepted");
        retired.enabled=0x1000;
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,0,retired,0,32,
                work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_INVALID_ARGUMENT && count==0,"retired MicroPDF417 ID accepted");
        retired.enabled=0x7fe70;
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,0,retired,0,32,
                work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_INVALID_ARGUMENT && count==0,"ABI13 all mask accepted");
        const std::uint32_t only_mask=dotcode_fixture ? 0x10000 : data_bar_fixture ? 0x8000
            : iata_fixture ? 0x40000 : qr_fixture ? 0x200 : pdf_fixture ? 0x800 : han_fixture ? 0x80000 : 0x20000;
        const bool retail_fixture=!data_bar_fixture && !dotcode_fixture && !iata_fixture && !qr_fixture && !pdf_fixture && !han_fixture;
        if(retail_fixture) {
            auto wrong_subtype=all;
            wrong_subtype.enabled=only_mask;
            wrong_subtype.ean_upc_subtypes=1u << (BARRY_EAN_UPC_EAN_8-1);
            status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,0,wrong_subtype,0,32,
                    work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
            require(status==BARRY_OK && count==0 && complete==1,"excluded EAN-13 subtype decoded");
        }
        auto only=all;
        only.enabled=only_mask;
        if(retail_fixture)only.ean_upc_subtypes=1u << (BARRY_EAN_UPC_EAN_13-1);
        status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,1001,only,0,32,
                work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
        require(status==BARRY_OK && count==1,"owner unusable after invalid requests");
        expected(work[0],fixture);
        if(qr_fixture || pdf_fixture || omni) {
            BarryRegion supplied{};
            std::copy(retained.begin(),retained.end(),std::begin(supplied.corners));
            status=barry_find_regions_gray(scanner.get(),pixels.get(),length,width,height,stride,0,only,0,32,
                    regions.data(),regions.size(),&count,&complete,&stop,&elapsed,&execution);
            require(status==BARRY_OK && complete==1 && count==1,"selected subtype did not localize");
            status=barry_decode_regions_gray(scanner.get(),pixels.get(),length,width,height,stride,
                    &supplied,1,0,only,0,work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
            require(status==BARRY_OK && complete==1 && count==1 && localization==0,"selected subtype did not decode");
            expected(work[0],fixture);
            for(bool empty : {false, true}) {
                auto filtered=only;
                if(qr_fixture)filtered.qr_subtypes=empty ? 0u : 1u<<(BARRY_QR_MODEL_2-1);
                if(pdf_fixture)filtered.pdf417_subtypes=empty ? 0u : 1u<<(BARRY_PDF417_MICROPDF417-1);
                if(omni)filtered.databar_subtypes=empty ? 0u : 1u<<(BARRY_DATABAR_SUBTYPE_LIMITED-1);
                status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,0,filtered,0,32,
                        work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
                require(status==BARRY_OK && complete==1 && count==0,"excluded subtype scanned");
                status=barry_find_regions_gray(scanner.get(),pixels.get(),length,width,height,stride,0,filtered,0,32,
                        regions.data(),regions.size(),&count,&complete,&stop,&elapsed,&execution);
                require(status==BARRY_OK && complete==1 && count==0,"excluded subtype localized");
                status=barry_decode_regions_gray(scanner.get(),pixels.get(),length,width,height,stride,
                        &supplied,1,0,filtered,0,work.data(),work.size(),&count,&complete,&stop,
                        &elapsed,&localization,&execution);
                require(status==BARRY_OK && complete==1 && count==0 && localization==0,"excluded subtype decoded");
            }
        }
        if(iata_fixture) {
            auto out_of_range=only;
            out_of_range.itf_min_length=out_of_range.itf_max_length=0;
            status=barry_scan_gray(scanner.get(),pixels.get(),length,width,height,stride,0,out_of_range,0,32,
                    work.data(),work.size(),&count,&complete,&stop,&elapsed,&localization,&execution);
            require(status==BARRY_OK && complete==1 && count==0,"explicit maximum zero did not exclude IATA");
            status=barry_find_regions_gray(scanner.get(),pixels.get(),length,width,height,stride,0,out_of_range,0,32,
                    regions.data(),regions.size(),&count,&complete,&stop,&elapsed,&execution);
            require(status==BARRY_OK && complete==1 && count>0,"length bounds suppressed geometric proposals");
            const auto iata_count=count;
            status=barry_decode_regions_gray(scanner.get(),pixels.get(),length,width,height,stride,
                    regions.data(),iata_count,0,out_of_range,0,work.data(),work.size(),&count,&complete,&stop,
                    &elapsed,&localization,&execution);
            require(status==BARRY_OK && complete==1 && count==0 && localization==0,
                    "supplied IATA exceeded explicit maximum zero");
            status=barry_decode_regions_gray(scanner.get(),pixels.get(),length,width,height,stride,
                    regions.data(),iata_count,0,only,0,work.data(),work.size(),&count,&complete,&stop,
                    &elapsed,&localization,&execution);
            require(status==BARRY_OK && complete==1 && count==1 && localization==0,
                    "supplied IATA excluded by exact inclusive bounds");
            expected(work[0],fixture);
        }
        // Destroy native scratch before checking the first caller-provided snapshot.
        scanner.reset();
        expected(first[0],fixture);
        require(std::equal(retained.begin(),retained.end(),std::begin(first[0].corners)),"retained geometry changed");
        require(fingerprint(pixels.get(),length)==original,"borrowed pixels changed");
        std::cout << "{\"cpp_abi\":" << abi << ",\"typed_payload\":\""
                  << (dotcode_fixture ? "DOTCODE:" : data_bar_fixture ? "GS1_DATABAR:" : iata_fixture ? "ITF:"
                      : qr_fixture ? "QR_CODE:" : pdf_fixture ? "PDF417:" : han_fixture ? "HAN_XIN:" : "EAN_UPC:");
        if(binary) {
            constexpr char hex[]="0123456789abcdef";
            const auto &details=*barry_barcode_dotcode(&first[0]);
            for(std::size_t i=0;i<details.payload_length;i++)
                std::cout << hex[details.payload[i]>>4] << hex[details.payload[i]&15];
        } else {
            std::cout.write(first[0].text,first[0].text_length);
        }
        std::cout << '"';
        std::cout << ",\"itf_info\":" << (iata_fixture ? "{\"subtype\":\"IATA_2_OF_5\"}" : "null");
        if(qr_fixture) {
            const auto &qr=first[0].qr_info;
            std::cout << ",\"qr_subtype\":\"MICRO_QR\",\"qr_version\":" << qr.version
                      << ",\"qr_error\":\"DETECTION_ONLY\",\"qr_mask\":" << qr.mask;
        }
        if(pdf_fixture) {
            const auto &pdf=*barry_barcode_pdf417(&first[0]);
            std::cout << ",\"pdf417_subtype\":\"STANDARD\",\"variant\":\"compact\",\"rows\":" << pdf.rows
                      << ",\"columns\":" << pdf.columns;
        }
        if(qr_fixture || pdf_fixture || omni) std::cout << ",\"same_pixel_subtype_controls\":true";
        if(retail_fixture) {
            const auto &details=*barry_barcode_ean_upc(&first[0]);
            std::cout << ",\"ean_upc_info\":{\"subtype\":\"EAN_13\",\"supplement\":";
            if(details.supplement_length) {
                std::cout << '"';
                std::cout.write(first[0].text+first[0].text_length-details.supplement_length,details.supplement_length);
                std::cout << '"';
            } else std::cout << "null";
            std::cout << '}';
        }
        if(data_bar_fixture) {
            const auto &details=*barry_barcode_data_bar(&first[0]);
            std::cout << ",\"data_bar_info\":{\"layout\":\""
                      << (omni ? "OMNIDIRECTIONAL_OR_TRUNCATED" : "LIMITED")
                      << "\",\"data_rows\":" << unsigned(details.data_rows)
                      << ",\"linkage\":\"" << (omni ? "STANDALONE" : "CC_A")
                      << "\",\"primary_length\":" << details.primary_length << ",\"secondary_offset\":";
            if (omni) std::cout << "null"; else std::cout << details.secondary_offset;
            std::cout << ",\"extra_packets\":[]}";
        }
        if(dotcode_fixture) {
            const auto &d=*barry_barcode_dotcode(&first[0]);
            std::cout << ",\"dotcode_info\":{\"payload_bytes\":[";
            for(std::size_t i=0;i<d.payload_length;i++)
                std::cout << (i ? "," : "") << unsigned(d.payload[i]);
            std::cout << "],\"has_text\":" << (d.has_text ? "true" : "false") << ",\"rows\":" << d.rows
                      << ",\"columns\":" << d.columns << ",\"mask\":" << d.mask
                      << ",\"corrected_codewords\":" << d.corrected_codewords
                      << ",\"gs1\":false,\"reader_programming\":false,\"macro_format\":null"
                      << ",\"sequence_index\":null,\"sequence_count\":null,\"eci_controls\":[";
            for(std::size_t i=0;i<d.eci_count;i++)
                std::cout << (i ? "," : "") << '[' << d.eci_controls[i].offset << ',' << d.eci_controls[i].assignment << ']';
            std::cout << "]}";
        }
        std::cout << ",\"full_scan\":true,\"localize_then_supplied\":true,\"capacity_preflight\":true,\"expiry_reuse\":true,\"owned_after_close\":true,\"full_api_ms\":" << full_elapsed << ",\"execution\":{\"available_cpus\":" << execution.available_cpus << ",\"participant_limit\":" << execution.participant_limit << ",\"pool_helpers\":" << execution.pool_helpers << ",\"participants_used\":" << execution.participants_used << ",\"peak_participants\":" << execution.peak_participants << "}}\n";
        return 0;
    } catch (const std::exception &error) {
        std::cerr << "C++ Barry smoke: " << error.what() << '\n';
        return 1;
    }
}
