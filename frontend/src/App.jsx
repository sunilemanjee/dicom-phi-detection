import { useState, useEffect, useCallback } from "react";
import ImageList from "./components/ImageList";
import ImageViewer from "./components/ImageViewer";
import DetectionPanel from "./components/DetectionPanel";
import { listImages, getImage, processImage, confirmAndRedact, resetDemo, imageUrl, redactedImageUrl, exportDicomUrl, askVlmStream } from "./api";
import "./App.css";

export default function App() {
  const [images, setImages] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [doc, setDoc] = useState(null);
  const [loading, setLoading] = useState(false);
  const [processing, setProcessing] = useState(false);
  const [error, setError] = useState(null);
  const [selectedBlocks, setSelectedBlocks] = useState(new Set());
  const [activeTab, setActiveTab] = useState("original");
  const [redactConfirmed, setRedactConfirmed] = useState(false);
  const [vlmQuestion, setVlmQuestion] = useState("Describe this image in detail.");
  const [vlmAnswer, setVlmAnswer] = useState(null);
  const [vlmLoading, setVlmLoading] = useState(false);
  const [vlmError, setVlmError] = useState(null);

  useEffect(() => {
    listImages().then(setImages).catch(() => setError("Failed to load images"));
  }, []);

  const selectImage = useCallback(async (id) => {
    setSelectedId(id);
    setSelectedBlocks(new Set());
    setActiveTab("original");
    setRedactConfirmed(false);
    setError(null);
    setVlmAnswer(null);
    setVlmError(null);
    setVlmQuestion("Describe this image in detail.");
    setLoading(true);
    try {
      const d = await getImage(id);
      setDoc(d);
    } catch {
      setError("Failed to load image");
    } finally {
      setLoading(false);
    }
  }, []);

  const handleProcess = async () => {
    if (!selectedId) return;
    setProcessing(true);
    setError(null);
    try {
      const result = await processImage(selectedId);
      const updated = await getImage(selectedId);
      setDoc(updated);
      setImages((imgs) =>
        imgs.map((img) =>
          img.id === selectedId ? { ...img, processed: true, phi_summary: result.phi_summary } : img
        )
      );
    } catch (e) {
      setError("Processing failed: " + e.message);
    } finally {
      setProcessing(false);
    }
  };

  const toggleBlock = (i) => {
    setSelectedBlocks((prev) => {
      const next = new Set(prev);
      next.has(i) ? next.delete(i) : next.add(i);
      return next;
    });
  };

  const handleConfirm = async () => {
    if (!selectedId || selectedBlocks.size === 0) return;
    setLoading(true);
    setError(null);
    try {
      const wasAlreadyRedacted = doc?.redacted;
      await confirmAndRedact(selectedId, [...selectedBlocks]);
      setRedactConfirmed(true);
      setSelectedBlocks(new Set());
      if (!wasAlreadyRedacted) setActiveTab("redacted");
      const updated = await getImage(selectedId);
      setDoc(updated);
      setImages((imgs) =>
        imgs.map((img) =>
          img.id === selectedId ? { ...img, redacted: true, user_confirmed: true } : img
        )
      );
    } catch (e) {
      setError("Redaction failed: " + e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleReset = async () => {
    if (!window.confirm("Reset all images? This clears all redactions and processing results.")) return;
    setLoading(true);
    setError(null);
    try {
      await resetDemo();
      setSelectedId(null);
      setDoc(null);
      setSelectedBlocks(new Set());
      setActiveTab("original");
      setRedactConfirmed(false);
      const refreshed = await listImages();
      setImages(refreshed);
    } catch (e) {
      setError("Reset failed: " + e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleAskVlm = async () => {
    if (!selectedId || vlmLoading) return;
    setVlmLoading(true);
    setVlmError(null);
    setVlmAnswer("");
    try {
      await askVlmStream(
        selectedId,
        vlmQuestion,
        (chunk) => setVlmAnswer((prev) => prev + chunk),
        () => setVlmLoading(false),
        (err) => { setVlmError("VLM error: " + err); setVlmLoading(false); },
      );
    } catch (e) {
      setVlmError("VLM error: " + e.message);
      setVlmLoading(false);
    }
  };

  const blocks = doc?.ocr_blocks || [];
  const phiSummary = doc?.phi_summary || {};
  const termEvidence = doc?.term_evidence || null;
  const redactedBlockIndices = doc?.redacted_block_indices || [];
  const isProcessed = doc?.processed;
  const isRedacted = doc?.redacted;

  return (
    <div className="app">
      <header className="app-header">
        <div className="header-title">
          <span className="header-icon">🏥</span>
          <h1>DICOM PHI Detector</h1>
        </div>
        <div className="header-sub">Automated PHI / PII detection in medical imaging</div>
        <button className="btn btn-reset" onClick={handleReset} title="Clear all redactions and processing results">
          Reset Demo
        </button>
      </header>

      <div className="app-body">
        {/* Left sidebar: image list */}
        <aside className="sidebar">
          <ImageList images={images} selectedId={selectedId} onSelect={selectImage} />
        </aside>

        {/* Main content */}
        <main className="main-content">
          {!selectedId && (
            <div className="empty-state">
              <div className="empty-icon">🔍</div>
              <p>Select an image to begin PHI detection</p>
            </div>
          )}

          {selectedId && (
            <>
              {/* Toolbar */}
              <div className="toolbar">
                <div className="toolbar-left">
                  <span className="toolbar-filename">{doc?.file_name}</span>
                  {phiSummary.detected && (
                    <span className="toolbar-badge phi">
                      ⚠ {phiSummary.matched_labels?.length || 0} PHI type{phiSummary.matched_labels?.length !== 1 ? "s" : ""} found
                    </span>
                  )}
                  {isProcessed && !phiSummary.detected && (
                    <span className="toolbar-badge clean">✓ No PHI detected</span>
                  )}
                  {isRedacted && <span className="toolbar-badge redacted">● Redacted</span>}
                </div>
                <div className="toolbar-right">
                  {!isProcessed && (
                    <button className="btn btn-process" onClick={handleProcess} disabled={processing || loading}>
                      {processing ? "Processing…" : "Run PHI Detection"}
                    </button>
                  )}
                  {isProcessed && (
                    <button className="btn btn-reprocess" onClick={handleProcess} disabled={processing || loading}>
                      {processing ? "Processing…" : "Re-run"}
                    </button>
                  )}
                </div>
              </div>

              {error && <div className="error-banner">{error}</div>}

              {/* Ground truth indicator */}
              {doc && (
                <div className={`ground-truth ${doc.contains_phi ? "gt-phi" : "gt-clean"}`}>
                  Ground truth: {doc.contains_phi ? "Contains PHI" : "No PHI"}
                </div>
              )}

              {/* Tabs */}
              <div className="tabs">
                <button
                  className={`tab ${activeTab === "original" ? "active" : ""}`}
                  onClick={() => setActiveTab("original")}
                >
                  Original
                </button>
                {isRedacted && (
                  <button
                    className={`tab ${activeTab === "redacted" ? "active" : ""}`}
                    onClick={() => setActiveTab("redacted")}
                  >
                    Redacted
                  </button>
                )}
                {isProcessed && (
                  <button
                    className={`tab ${activeTab === "compare" ? "active" : ""}`}
                    onClick={() => setActiveTab("compare")}
                    disabled={!isRedacted}
                  >
                    Compare
                  </button>
                )}
              </div>

              <div className="content-grid">
                {/* Image panel */}
                <div className="image-panel">
                  {loading && <div className="loader">Loading…</div>}

                  {!loading && activeTab === "original" && selectedId && (
                    <>
                      <ImageViewer
                        imageUrl={imageUrl(selectedId)}
                        blocks={isProcessed ? blocks : []}
                        selectedBlocks={selectedBlocks}
                        onToggleBlock={toggleBlock}
                      />
                      <div className="vlm-panel">
                        <div className="vlm-title">Ask about this image</div>
                        <div className="vlm-suggestions">
                          {["Describe this image in detail.", "Does this image contain PHI data?"].map((q) => (
                            <button
                              key={q}
                              className="vlm-suggestion"
                              onClick={() => setVlmQuestion(q)}
                              disabled={vlmLoading}
                            >
                              {q}
                            </button>
                          ))}
                        </div>
                        <div className="vlm-input-row">
                          <input
                            className="vlm-input"
                            type="text"
                            value={vlmQuestion}
                            onChange={(e) => setVlmQuestion(e.target.value)}
                            onKeyDown={(e) => e.key === "Enter" && handleAskVlm()}
                            placeholder="Ask a question about this image…"
                            disabled={vlmLoading}
                          />
                          <button
                            className="btn btn-ask"
                            onClick={handleAskVlm}
                            disabled={vlmLoading || !vlmQuestion.trim()}
                          >
                            {vlmLoading ? "Asking…" : "Ask"}
                          </button>
                        </div>
                        {vlmError && <div className="vlm-error">{vlmError}</div>}
                        {vlmAnswer && (
                          <div className="vlm-answer">
                            <div className="vlm-answer-label">VLM Response</div>
                            <div className="vlm-answer-text">{vlmAnswer}</div>
                          </div>
                        )}
                      </div>
                    </>
                  )}

                  {!loading && activeTab === "redacted" && isRedacted && (
                    <div>
                      <img
                        src={`${redactedImageUrl(selectedId)}?t=${Date.now()}`}
                        alt="Redacted DICOM"
                        style={{ width: "100%" }}
                      />
                      <div className="redacted-actions">
                        <a
                          className="btn btn-download"
                          href={`${redactedImageUrl(selectedId)}?t=${Date.now()}`}
                          download={`redacted_${doc?.file_name}`}
                        >
                          Download Redacted JPEG
                        </a>
                        <a
                          className="btn btn-export-dicom"
                          href={exportDicomUrl(selectedId)}
                          download
                        >
                          Export as DICOM
                        </a>
                      </div>
                    </div>
                  )}

                  {!loading && activeTab === "compare" && isRedacted && (
                    <div className="compare-grid">
                      <div>
                        <div className="compare-label">Original</div>
                        <img src={imageUrl(selectedId)} alt="Original" style={{ width: "100%" }} />
                      </div>
                      <div>
                        <div className="compare-label">Redacted</div>
                        <img
                          src={`${redactedImageUrl(selectedId)}?t=${Date.now()}`}
                          alt="Redacted"
                          style={{ width: "100%" }}
                        />
                      </div>
                    </div>
                  )}

                  {!loading && !isProcessed && activeTab === "original" && (
                    <div className="process-hint">
                      Click "Run PHI Detection" to extract text and analyze for PHI
                    </div>
                  )}
                </div>

                {/* Detection panel */}
                {isProcessed && (
                  <div className="detections-wrapper">
                    {/* Summary */}
                    {phiSummary.sources?.length > 0 && (
                      <div className="phi-summary">
                        <div className="summary-title">Detection Sources</div>
                        <div className="summary-sources">
                          {phiSummary.sources.map((s) => (
                            <span key={s} className="source-chip">{s}</span>
                          ))}
                        </div>
                        {phiSummary.matched_labels?.length > 0 && (
                          <div className="summary-labels">
                            {phiSummary.matched_labels.slice(0, 8).map((l) => (
                              <span key={l} className="label-chip">{l}</span>
                            ))}
                          </div>
                        )}
                      </div>
                    )}

                    <DetectionPanel
                      blocks={blocks}
                      termEvidence={termEvidence}
                      selectedBlocks={selectedBlocks}
                      onToggleBlock={toggleBlock}
                      onConfirm={handleConfirm}
                      redacted={isRedacted}
                      redactedBlockIndices={redactedBlockIndices}
                    />
                  </div>
                )}
              </div>
            </>
          )}
        </main>
      </div>
    </div>
  );
}
