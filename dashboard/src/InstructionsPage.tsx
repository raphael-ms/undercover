import { useEffect, useState } from "react";
import { getInstructions, type Instructions } from "./api";

export function InstructionsPage() {
  const [instructions, setInstructions] = useState<Instructions>();
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    getInstructions().then(
      (loaded) => {
        setInstructions(loaded);
      },
      () => {
        setFailed(true);
      },
    );
  }, []);

  return (
    <>
      <header className="page-header">
        <h1>Agent instructions</h1>
        <p className="muted">
          What the UnderCover Agent follows when it runs the queue and when it
          works each claim. Read only.
        </p>
      </header>
      {instructions === undefined ? (
        <p className="muted">
          {failed ? "Could not load the instructions." : "Loading"}
        </p>
      ) : (
        <>
          <h2>Running the queue</h2>
          <pre className="panel instructions">{instructions.queue}</pre>
          <h2>Working a claim</h2>
          <pre className="panel instructions">{instructions.claim}</pre>
        </>
      )}
    </>
  );
}
