import type { DecisionKind, Status, TodoStatus } from "./api";
import { decisionLabels, statusLabels, todoLabels } from "./format";

export function StatusBadge({ status }: Readonly<{ status: Status }>) {
  return (
    <span className={`badge status-${status}`}>{statusLabels[status]}</span>
  );
}

export function DecisionBadge({
  decision,
}: Readonly<{ decision: DecisionKind }>) {
  return (
    <span className={`badge decision-${decision}`}>
      {decisionLabels[decision]}
    </span>
  );
}

export function TodoBadge({ status }: Readonly<{ status: TodoStatus }>) {
  return <span className={`badge todo-${status}`}>{todoLabels[status]}</span>;
}
