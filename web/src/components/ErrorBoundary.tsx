import { Component, type ErrorInfo, type ReactNode } from "react";

interface ErrorBoundaryProps {
  children: ReactNode;
}

interface ErrorBoundaryState {
  hasError: boolean;
  message: string | null;
}

export class ErrorBoundary extends Component<ErrorBoundaryProps, ErrorBoundaryState> {
  state: ErrorBoundaryState = { hasError: false, message: null };

  static getDerivedStateFromError(error: Error): ErrorBoundaryState {
    return {
      hasError: true,
      message: error.message || "页面渲染时发生意外错误",
    };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Error details are captured in state and displayed via accessible fallback UI.
  }

  private reset = () => {
    this.setState({ hasError: false, message: null });
  };

  render() {
    if (this.state.hasError) {
      return (
        <main className="backend-gate" role="alert">
          <section className="backend-gate-card">
            <p className="eyebrow">页面恢复</p>
            <h1>研究台视图暂时中断</h1>
            <p className="muted">{this.state.message ?? "发生了未预期的界面错误，你的本地数据未受影响。"}</p>
            <div className="inline-actions">
              <button type="button" className="primary-button" onClick={this.reset}>尝试恢复视图</button>
              <button type="button" className="secondary-button" onClick={() => window.location.reload()}>重新加载页面</button>
            </div>
          </section>
        </main>
      );
    }
    return this.props.children;
  }
}
