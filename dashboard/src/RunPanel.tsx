import { getLatestRun } from "./api";
import { TodoBadge } from "./Badges";
import { dateTime } from "./format";
import { usePolling } from "./usePolling";

export function RunPanel() {
  const { data: run, failed } = usePolling(getLatestRun, 3000);

  if (!run) {
    return (
      <section className="panel run-panel" aria-labelledby="run">
        <h2 id="run">Current run</h2>
        <p className="muted">{failed ? "No runs yet." : "Loading the run"}</p>
      </section>
    );
  }

  return (
    <section className="panel run-panel" aria-labelledby="run">
      <h2 id="run">Current run</h2>
      <p className="muted">
        Started {dateTime(run.started_at)}. {String(run.claims_started)} of{" "}
        {String(run.cap)} claims started.{" "}
        {run.finished_at
          ? `Finished ${dateTime(run.finished_at)}.`
          : "Still running."}
      </p>
      {run.todos.length ? (
        <ol className="todos" aria-label="To-do list">
          {run.todos.map((todo) => (
            <li key={todo.content}>
              <TodoBadge status={todo.status} />
              <span>{todo.content}</span>
            </li>
          ))}
        </ol>
      ) : (
        <p className="muted">The agent has not written its to-do list yet.</p>
      )}
      {run.summary && <p className="run-summary">{run.summary}</p>}
    </section>
  );
}
