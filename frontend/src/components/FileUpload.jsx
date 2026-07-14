import { useRef, useState } from "react";

function FileUpload({ selectedFile, onFileSelected, onUpload, disabled }) {
  const inputRef = useRef(null);
  const [isDragActive, setIsDragActive] = useState(false);

  const chooseFile = () => {
    if (!disabled) {
      inputRef.current?.click();
    }
  };

  const onDrop = (event) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragActive(false);
    if (disabled) return;
    const file = event.dataTransfer.files?.[0];
    if (file) {
      onFileSelected(file);
    }
  };

  const onDragOver = (event) => {
    event.preventDefault();
    event.stopPropagation();
    if (!disabled) {
      setIsDragActive(true);
    }
  };

  const onDragLeave = (event) => {
    event.preventDefault();
    event.stopPropagation();
    setIsDragActive(false);
  };

  return (
    <section className="card">
      <h2>Upload DWF</h2>
      <div
        className={`dropzone ${isDragActive ? "dropzone-active" : ""} ${disabled ? "dropzone-disabled" : ""}`}
        onDrop={onDrop}
        onDragOver={onDragOver}
        onDragLeave={onDragLeave}
      >
        <p>Drag and drop your DWF file here</p>
        <small className="dropzone-subtitle">Engineering drawing workflow: DWF -&gt; DXF -&gt; semantic JSON</small>
        <button type="button" className="button button-secondary" onClick={chooseFile} disabled={disabled}>
          Browse
        </button>
        <input
          ref={inputRef}
          type="file"
          accept=".dwf"
          className="hidden-input"
          onChange={(e) => onFileSelected(e.target.files?.[0] || null)}
          disabled={disabled}
        />
      </div>
      <p className="filename">Selected file: {selectedFile ? selectedFile.name : "None"}</p>
      <button type="button" className="button" onClick={onUpload} disabled={!selectedFile || disabled}>
        {disabled ? "Processing..." : "Upload"}
      </button>
    </section>
  );
}

export default FileUpload;
