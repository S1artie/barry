// MIT License - see LICENSE file in the project root for details.
// SPDX-License-Identifier: MIT
// Copyright (c) 2026 Barry contributors

import { inspect } from 'node:util';

const CANCELLED = new Set(['cancelledByParent', 'testAborted', 'testTimeoutFailure']);
const TRUNCATED = '\n… [truncated] …\n';

function bounded(text, limit = 4096) {
    if (Buffer.byteLength(text) <= limit) return text;
    // Leave room for replacement characters if a slice cuts a UTF-8 sequence.
    const half = Math.floor((limit - Buffer.byteLength(TRUNCATED) - 8) / 2);
    const head = Buffer.from(text.slice(0, half)).subarray(0, half);
    const tail = Buffer.from(text.slice(-half)).subarray(-half);
    return head.toString() + TRUNCATED + tail.toString();
}

function describe(value) {
    if (typeof value === 'string') return value;
    if (typeof value?.message === 'string') return value.message;
    return inspect(value, { depth: 0, maxStringLength: 2048, maxArrayLength: 8, customInspect: false });
}

// TAP remains the authoritative summary. This stream supplies only terminal
// event details, including nested tests and file-process diagnostics.
export default async function* (source) {
    for await (const { type, data } of source) {
        if (type !== 'test:pass' && type !== 'test:fail') continue;
        const { name, file, nesting, skip, todo, details } = data;
        const error = details?.error;
        const failure = error?.failureType;
        const status = skip ? 'skipped' : todo ? 'todo' : CANCELLED.has(failure) ? 'cancelled'
            : type === 'test:pass' ? 'passed' : 'failed';
        const row = { id: name, status, nesting };
        if (typeof file === 'string') row.file = file;
        const elapsed = details?.duration_ms;
        if (Number.isFinite(elapsed) && elapsed >= 0) row.elapsed_ms = elapsed;
        // Node reports propagated parent failures and may report a file process
        // as a separate outcome. They are context, not extra runner counts.
        if (name === file || failure === 'subtestsFailed' || (!error && details?.type === 'suite')) {
            row.wrapper = true;
        }
        const annotation = typeof skip === 'string' ? skip : typeof todo === 'string' ? todo : '';
        const cause = error?.cause ?? error;
        const message = error === undefined ? '' : describe(cause);
        if (annotation || message) row.reason = bounded([annotation, message].filter(Boolean).join('\n'));
        const stack = cause?.stack ?? error?.stack;
        if (typeof stack === 'string') row.stack = bounded(stack);
        yield `${JSON.stringify(row)}\n`;
    }
}
