const SOURCE_LABELS = {
  regex: "Regex Pattern",
  ner: "Named Entity Recognition",
  zero_shot: "Zero-Shot Classifier",
  qa: "Q&A Model",
};

const SEVERITY_COLOR = {
  high: "#ef4444",
  medium: "#f59e0b",
  low: "#6b7280",
};

const CATEGORY_ICONS = {
  identity: "👤",
  clinical: "🏥",
  contact: "📞",
  financial: "💳",
  location: "📍",
};

function Detection({ det }) {
  return (
    <div className="detection-item">
      <div className="detection-header">
        <span
          className="detection-severity"
          style={{ background: SEVERITY_COLOR[det.severity] || "#6b7280" }}
        >
          {det.severity}
        </span>
        <span className="detection-label">{det.label}</span>
        <span className="detection-source">{SOURCE_LABELS[det.source] || det.source}</span>
      </div>
      <div className="detection-desc">{det.description}</div>
    </div>
  );
}

function TermHit({ hit }) {
  return (
    <div className="term-hit">
      <span className="term-icon">{CATEGORY_ICONS[hit.category] || "🔎"}</span>
      <span className="term-label">{hit.label}</span>
      <span className="term-value">"{hit.term}"</span>
      <span
        className="term-severity"
        style={{ background: SEVERITY_COLOR[hit.severity] || "#6b7280" }}
      >
        {hit.severity}
      </span>
      <span className="term-score">score: {hit.score.toFixed(2)}</span>
    </div>
  );
}

function TermEvidenceSection({ termEvidence }) {
  if (!termEvidence) return null;
  const ocrHits = termEvidence.ocr_hits || [];
  const descHits = termEvidence.description_hits || [];
  if (ocrHits.length === 0 && descHits.length === 0) return null;

  return (
    <div className="term-evidence-section">
      <h4 className="term-evidence-title">Keyword Evidence</h4>
      <p className="term-evidence-hint">
        PHI-related terms matched in OCR text and image description via percolator.
        Higher score = stronger match signal.
      </p>

      {ocrHits.length > 0 && (
        <div className="term-group">
          <div className="term-group-label">OCR Text ({ocrHits.length} term{ocrHits.length !== 1 ? "s" : ""})</div>
          {ocrHits.map((h, i) => <TermHit key={i} hit={h} />)}
        </div>
      )}

      {descHits.length > 0 && (
        <div className="term-group">
          <div className="term-group-label">Image Description ({descHits.length} term{descHits.length !== 1 ? "s" : ""})</div>
          {descHits.map((h, i) => <TermHit key={i} hit={h} />)}
        </div>
      )}
    </div>
  );
}

export default function DetectionPanel({ blocks, termEvidence, selectedBlocks, onToggleBlock, onConfirm, redacted, redactedBlockIndices }) {
  const alreadyRedacted = new Set(redactedBlockIndices || []);
  const blocksWithPhi = blocks.filter((b) => b.phi_detections?.length > 0);
  const hasTermEvidence = (termEvidence?.ocr_hits?.length > 0) || (termEvidence?.description_hits?.length > 0);
  const noDetections = blocksWithPhi.length === 0 && !hasTermEvidence;
  const newSelectionsExist = selectedBlocks.size > 0 && [...selectedBlocks].some(i => !alreadyRedacted.has(i));

  return (
    <div className="detection-panel">
      <h3 className="panel-title">PHI Detection Results</h3>

      {noDetections && (
        <div className="no-detections">No PHI or PII detected in this image.</div>
      )}

      {/* Per-block OCR + model detections */}
      {blocks.map((block, i) => {
        const hasDetections = block.phi_detections?.length > 0;
        const isSelected = selectedBlocks.has(i);
        const wasRedacted = alreadyRedacted.has(i);
        return (
          <div
            key={i}
            className={`ocr-block ${hasDetections ? "has-phi" : ""} ${isSelected ? "block-selected" : ""} ${wasRedacted ? "block-already-redacted" : ""}`}
          >
            <div className="ocr-block-header">
              <label className="block-checkbox">
                {hasDetections && (
                  <input
                    type="checkbox"
                    checked={isSelected}
                    onChange={() => onToggleBlock(i)}
                    disabled={wasRedacted}
                  />
                )}
                <span className="ocr-text">"{block.text}"</span>
              </label>
              <div style={{ display: "flex", gap: 6, alignItems: "center" }}>
                {wasRedacted && (
                  <span className="redacted-block-badge">redacted</span>
                )}
                <span className="ocr-confidence">OCR: {(block.confidence * 100).toFixed(0)}%</span>
              </div>
            </div>

            {block.zero_shot_phi_score > 0 && (
              <div className="zs-score">
                Zero-shot PHI confidence: {(block.zero_shot_phi_score * 100).toFixed(1)}%
              </div>
            )}

            {block.qa_answer && block.qa_score > 0.1 && (
              <div className="qa-answer">
                Q&A: "{block.qa_answer}" ({(block.qa_score * 100).toFixed(1)}%)
              </div>
            )}

            {hasDetections && (
              <div className="detections-list">
                {block.phi_detections.map((det, j) => (
                  <Detection key={j} det={det} />
                ))}
              </div>
            )}
          </div>
        );
      })}

      {/* Keyword term percolator evidence */}
      <TermEvidenceSection termEvidence={termEvidence} />

      {!noDetections && (
        <div className="confirm-area">
          {redacted && (
            <p className="confirm-hint additional-hint">
              Image already redacted. Select additional PHI blocks below to redact more.
            </p>
          )}
          {!redacted && (
            <p className="confirm-hint">
              Check the blocks you agree contain PHI, then click Confirm & Redact.
            </p>
          )}
          <button
            className="btn btn-redact"
            disabled={!newSelectionsExist}
            onClick={onConfirm}
          >
            {redacted ? "Redact Additional" : "Confirm & Redact"} ({[...selectedBlocks].filter(i => !alreadyRedacted.has(i)).length} new block{[...selectedBlocks].filter(i => !alreadyRedacted.has(i)).length !== 1 ? "s" : ""})
          </button>
        </div>
      )}
    </div>
  );
}
