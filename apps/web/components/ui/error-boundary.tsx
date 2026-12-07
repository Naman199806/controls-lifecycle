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
        <div>
          <ErrorNotice error={this.state.error} />
          <button type="button" onClick={() => this.setState({ error: null })} className="mt-2 border border-slate-400 bg-white px-3 py-1 hover:bg-slate-200">
            Try again
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
