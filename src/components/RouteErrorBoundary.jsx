import { Component } from 'react';

export default class RouteErrorBoundary extends Component {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() {
    if (!this.state.failed) return this.props.children;
    return <main className="route-error" role="alert"><h1>页面加载遇到了问题</h1>
      <p>已保存的本机草稿会在重新打开后恢复。</p><button type="button" onClick={() => window.location.reload()}>重新加载</button></main>;
  }
}
