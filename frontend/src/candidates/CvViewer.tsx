import { useEffect, useState } from "react";
import { fetchCv } from "../api/candidates";

// The CV endpoint needs the Bearer header, so a plain link would fail. Fetch it, then link the blob.
export function CvViewer({ candidateId }: { candidateId: number }) {
  const [url, setUrl] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let objectUrl: string | null = null;
    let current = true;
    fetchCv(candidateId).then(
      (blob) => {
        if (!current) return;
        objectUrl = URL.createObjectURL(blob);
        setUrl(objectUrl);
      },
      () => current && setError("Could not load the CV"),
    );
    return () => {
      current = false;
      if (objectUrl) URL.revokeObjectURL(objectUrl);
    };
  }, [candidateId]);

  if (error) return <p role="alert">{error}</p>;
  if (!url) return <p>Loading CV...</p>;
  return (
    <a href={url} target="_blank" rel="noreferrer">
      Open CV
    </a>
  );
}
