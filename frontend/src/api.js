const BASE = "/api";

export async function listImages() {
  const r = await fetch(`${BASE}/images`);
  return r.json();
}

export async function getImage(id) {
  const r = await fetch(`${BASE}/images/${id}`);
  return r.json();
}

export async function processImage(id) {
  const r = await fetch(`${BASE}/images/${id}/process`, { method: "POST" });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function confirmAndRedact(id, blockIndices) {
  const r = await fetch(`${BASE}/images/${id}/confirm`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ block_indices: blockIndices }),
  });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export async function resetDemo() {
  const r = await fetch(`${BASE}/reset`, { method: "POST" });
  if (!r.ok) throw new Error(await r.text());
  return r.json();
}

export function imageUrl(id) {
  return `${BASE}/images/${id}/file`;
}

export function redactedImageUrl(id) {
  return `${BASE}/images/${id}/redacted-file`;
}

export function exportDicomUrl(id) {
  return `${BASE}/images/${id}/export-dicom`;
}

export async function askVlmStream(id, question, onChunk, onDone, onError) {
  const r = await fetch(`${BASE}/images/${id}/ask`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question }),
  });
  if (!r.ok) { onError(await r.text()); return; }

  const reader = r.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split("\n");
    buffer = lines.pop();
    for (const line of lines) {
      if (!line.startsWith("data: ")) continue;
      const data = line.slice(6).trim();
      if (data === "[DONE]") { onDone(); return; }
      try {
        const chunk = JSON.parse(data);
        if (chunk.error) { onError(chunk.error); return; }
        if (chunk.content) onChunk(chunk.content);
      } catch {}
    }
  }
  onDone();
}
