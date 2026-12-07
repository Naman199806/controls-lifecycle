"use client";
import { Component, type ReactNode } from "react";
import { ErrorNotice } from "./error-notice";

type Props = { children: ReactNode };
type State = { error: Error | null };

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };
  static getDerivedStateFromError(error: Error): State {
    return { error };
  }
  render() {
    if (this.state.error) {
      return (
        <div className="space-y-2">
          <ErrorNotice error={this.state.error} />
          <button type="button" onClick={() => this.setState({ error: null })}
            className="h-10 rounded-md border border-line-strong bg-surface px-3.5 text-sm font-medium text-ink hover:bg-surface-sunken md:h-9">
            Try again
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
