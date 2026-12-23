// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors
// Strict noEmit client; all types come from the locally installed, packed product.
import init, {
  classifyBarryError, createWorkerRegionDecoder, createWorkerScanner, isBarcodeOf,
  LocalizationStop, validateScanOptions, workerProtocolVersion,
  type Barcode, type DecodeOptions, type DecodingResult, type RegionInput,
  type ScanOptions, type WorkerRegionDecoder,
} from '@slartie/barry';

export const protocol: 13 = workerProtocolVersion;
export const deadline: 1 = LocalizationStop.DEADLINE;

function linkedOptions(readLinkedComponent?: boolean): ScanOptions {
  const settings = {readLinkedComponent};
  return {symbologies: {enabled: ['GS1_DATABAR'], dataBar: {...settings}}};
}

export function describe(record: Barcode): string {
  if (isBarcodeOf(record, 'PDF417')) {
    const family: 'PDF417' = record.symbology;
    return JSON.stringify({family, subtype: record.pdf417Info.subtype, bytes: [...record.pdf417Info.payloadBytes]});
  }
  if (isBarcodeOf(record, 'QR_CODE')) return record.qrInfo.subtype;
  if (isBarcodeOf(record, 'GS1_DATABAR')) return JSON.stringify(record.dataBarInfo.extraPackets);
  if (isBarcodeOf(record, 'ITF')) return record.itfInfo.subtype;
  if (isBarcodeOf(record, 'EAN_UPC')) return record.eanUpcInfo.subtype;
  if (isBarcodeOf(record, 'DATA_MATRIX')) return String(record.dataMatrixInfo.payloadBytes.length);
  if (isBarcodeOf(record, 'DOTCODE')) return String(record.dotcodeInfo.payloadBytes.length);
  if (isBarcodeOf(record, 'HAN_XIN')) return JSON.stringify(record.hanXinInfo.eciControls);
  if (isBarcodeOf(record, 'MAXICODE')) return String(record.maxicodeInfo.payloadBytes.length);
  if (isBarcodeOf(record, 'AZTEC')) return String(record.aztecInfo.payloadBytes.length);
  if (isBarcodeOf(record, 'CODE_128')) { const family: 'CODE_128' = record.symbology; return family; }
  return record.text;
}

export async function consume(bytes: Uint8Array, width: number, height: number, config: unknown) {
  validateScanOptions('decodeRegionsGray', config);
  const options: DecodeOptions | undefined = config;
  const erroneous: ScanOptions = {
    // @ts-expect-error -- a misspelling must not be a supported option.
    budgetMS: 50,
  };
  const malformed: RegionInput = {
    // @ts-expect-error -- four coordinate pairs are required.
    corners: [0, 0, 1, 1] as const,
  };
  void erroneous; void malformed;
  const external = [{corners: [-1, 0, 8, 0, 8, 8, 0, 8] as const}] as const satisfies readonly RegionInput[];
  const arg = [bytes, width, height, width] as const;
  const module = await init({execution: 'serial'});
  const direct = new module.RegionDecoder();
  try {
    const scanner = await createWorkerScanner({execution: 'serial'});
    try {
      const found = await scanner.findRegionsGray(...arg, linkedOptions(undefined));
      direct.decodeRegionsGray(...arg, found.regions, linkedOptions(false));
      await scanner.scanGray(...arg, linkedOptions(true));
      const a: DecodingResult = direct.decodeRegionsGray(...arg, found.regions, options);
      direct.decodeRegionsGray(...arg, external, options);
      const decoder = await createWorkerRegionDecoder({execution: 'serial'});
      try {
        const status: 'open' | 'closing' | 'closed' | 'failed' = decoder.status;
        // The complete worker facade is substitutable for a decoder; the reverse is false.
        const owners: readonly WorkerRegionDecoder[] = [scanner, decoder];
        for (const owner of owners) {
          await owner.decodeRegionsGray(...arg, found.regions, options);
          await owner.decodeRegionsGray(...arg, external, options);
        }
        // @ts-expect-error -- region-only facade exposes no full-scan operation.
        void decoder.scanGray;
        // @ts-expect-error -- region-only facade exposes no localization operation.
        void decoder.findRegionsGray;
        return {status, partial: a.stopReason !== LocalizationStop.COMPLETE, records: a.barcodes.map(describe)};
      } finally { await decoder.close(); }
    } finally { await scanner.close(); }
  } catch (error: unknown) {
    if (classifyBarryError(error) === 'QUEUE_FULL') return {deferred: true};
    throw error;
  } finally { direct.close(); }
}
