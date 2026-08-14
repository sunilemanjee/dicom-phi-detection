import { useRef, useEffect, useState } from "react";

const SEVERITY_COLORS = {
  high: "rgba(239,68,68,0.85)",
  medium: "rgba(245,158,11,0.85)",
  low: "rgba(107,114,128,0.7)",
};

function getSeverity(block) {
  const dets = block.phi_detections || [];
  if (dets.some((d) => d.severity === "high")) return "high";
  if (dets.some((d) => d.severity === "medium")) return "medium";
  if (dets.length > 0) return "low";
  return null;
}

export default function ImageViewer({ imageUrl, blocks = [], selectedBlocks, onToggleBlock }) {
  const imgRef = useRef(null);
  const [imgSize, setImgSize] = useState({ w: 0, h: 0, natW: 0, natH: 0 });
  const [hoveredBlock, setHoveredBlock] = useState(null);

  function updateSize() {
    const img = imgRef.current;
    if (!img) return;
    setImgSize({
      w: img.offsetWidth,
      h: img.offsetHeight,
      natW: img.naturalWidth,
      natH: img.naturalHeight,
    });
  }

  useEffect(() => {
    const img = imgRef.current;
    if (!img) return;
    img.addEventListener("load", updateSize);
    window.addEventListener("resize", updateSize);
    updateSize();
    return () => {
      img.removeEventListener("load", updateSize);
      window.removeEventListener("resize", updateSize);
    };
  }, [imageUrl]);

  const scaleX = imgSize.natW > 0 ? imgSize.w / imgSize.natW : 1;
  const scaleY = imgSize.natH > 0 ? imgSize.h / imgSize.natH : 1;

  return (
    <div className="image-viewer" style={{ position: "relative", display: "inline-block", width: "100%" }}>
      <img
        ref={imgRef}
        src={imageUrl}
        alt="DICOM"
        style={{ width: "100%", display: "block" }}
        onLoad={updateSize}
      />
      <svg
        style={{
          position: "absolute",
          top: 0,
          left: 0,
          width: "100%",
          height: "100%",
          pointerEvents: "none",
        }}
        viewBox={`0 0 ${imgSize.w} ${imgSize.h}`}
      >
        {blocks.map((block, i) => {
          const severity = getSeverity(block);
          if (!severity) return null;
          const x = block.x * scaleX;
          const y = block.y * scaleY;
          const w = block.w * scaleX;
          const h = block.h * scaleY;
          const isSelected = selectedBlocks.has(i);
          const isHovered = hoveredBlock === i;
          const color = SEVERITY_COLORS[severity];
          return (
            <g key={i} style={{ pointerEvents: "all", cursor: "pointer" }}
              onClick={() => onToggleBlock(i)}
              onMouseEnter={() => setHoveredBlock(i)}
              onMouseLeave={() => setHoveredBlock(null)}
            >
              <rect
                x={x - 2} y={y - 2} width={w + 4} height={h + 4}
                fill={isSelected ? color : "transparent"}
                fillOpacity={isSelected ? 0.35 : 0}
                stroke={color}
                strokeWidth={isSelected || isHovered ? 3 : 2}
                strokeDasharray={isSelected ? "none" : "5,3"}
                rx={3}
              />
              {(isHovered || isSelected) && (
                <text x={x} y={y - 5} fontSize="11" fill={color} fontWeight="bold">
                  {block.phi_detections?.[0]?.label || "PHI"}
                </text>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}
