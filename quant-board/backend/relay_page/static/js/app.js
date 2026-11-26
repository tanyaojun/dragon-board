setView('overview');
loadAll();
setInterval(loadAll, 60000);
setInterval(() => { if (STATE.view === 'overview') { ovIndexLoad(); ovLbLoad(); } }, 30000);
jget('/api/hotlist-jev/relay-questions')
  .then(r => { STATE.criteria = (r || {}).questions || null; renderRelayTab(); })
  .catch(() => { /* 读口不可用：KPI/tooltip 回落摘要表 */ });
