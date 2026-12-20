setView('overview');
// 交易日历先行：节假日打开首屏即定位上一交易日；源失败降级周末判定，不阻断首屏
calEnsure().then(() => loadAll());
kplRefreshGate();   // 订阅开关全局顶栏常驻：启动即拉状态，不依赖进板块行情页
setInterval(loadAll, 60000);
setInterval(() => { if (STATE.view === 'overview') { ovIndexLoad(); ovLbLoad(); } }, 30000);
jget('/api/hotlist-jev/relay-questions')
  .then(r => { STATE.criteria = (r || {}).questions || null; renderRelayTab(); })
  .catch(() => { /* 读口不可用：KPI/tooltip 回落摘要表 */ });
