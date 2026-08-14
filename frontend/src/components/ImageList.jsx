export default function ImageList({ images, selectedId, onSelect }) {
  return (
    <div className="image-list">
      <h2 className="panel-title">DICOM Images</h2>
      {images.map((img) => {
        const hasPhi = img.phi_summary?.detected;
        const confirmed = img.user_confirmed;
        const redacted = img.redacted;
        const processed = img.processed;
        return (
          <div
            key={img.id}
            className={`image-item ${selectedId === img.id ? "selected" : ""}`}
            onClick={() => onSelect(img.id)}
          >
            <div className="image-item-name">{img.file_name}</div>
            <div className="image-item-badges">
              {!processed && <span className="badge badge-grey">Unprocessed</span>}
              {processed && hasPhi && !confirmed && (
                <span className="badge badge-red">PHI Detected</span>
              )}
              {processed && !hasPhi && (
                <span className="badge badge-green">Clean</span>
              )}
              {confirmed && !redacted && (
                <span className="badge badge-orange">Confirmed</span>
              )}
              {redacted && <span className="badge badge-black">Redacted</span>}
              {img.contains_phi && (
                <span className="badge badge-outline" title="Ground truth">GT:PHI</span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
