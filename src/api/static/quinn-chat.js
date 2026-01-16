// Quinn AI Chat - Simplified Implementation
let chatHistory = [];

async function sendChatMessage() {
    const inputEl = document.getElementById('chat-user-input');
    const msg = inputEl.value.trim();
    if (!msg) return;

    addMessageToChat('user', msg);
    inputEl.value = '';

    const chatMessagesEl = document.getElementById('chat-messages');
    const loadingMsg = document.createElement('div');
    loadingMsg.className = 'message quinn';
    loadingMsg.innerHTML = `
        <div class="avatar silvy" style="background:#f97316"><i data-lucide="zap" style="width:18px"></i></div>
        <div class="message-content"><div class="searching-spinner" style="border-top-color:#f97316"></div> Quinn is analyzing...</div>
    `;
    chatMessagesEl.appendChild(loadingMsg);
    chatMessagesEl.scrollTop = chatMessagesEl.scrollHeight;
    lucide.createIcons();

    try {
        const res = await fetch('/query/chat', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                message: msg,
                history: chatHistory
            })
        });
        const data = await res.json();

        chatMessagesEl.removeChild(loadingMsg);
        addMessageToChat('quinn', data.answer, data.chart);

        chatHistory.push({ user: msg, quinn: data.answer });
        if (chatHistory.length > 5) chatHistory.shift();

    } catch (err) {
        chatMessagesEl.removeChild(loadingMsg);
        addMessageToChat('quinn', 'I encountered an error while processing your request.');
    }
}

function addMessageToChat(role, content, chart = null) {
    const chatMessagesEl = document.getElementById('chat-messages');
    const msgDiv = document.createElement('div');
    msgDiv.className = `message ${role}`;
    
    if (role === 'quinn') {
        msgDiv.innerHTML = `
            <div class="avatar silvy" style="background:#f97316"><i data-lucide="zap" style="width:18px"></i></div>
            <div class="message-content">${content}</div>
        `;
    } else {
        msgDiv.innerHTML = `<div class="message-content">${content}</div>`;
    }
    
    chatMessagesEl.appendChild(msgDiv);
    
    if (chart) {
        const chartDiv = document.createElement('div');
        chartDiv.style.cssText = 'margin-top: 1rem; background: rgba(255,255,255,0.03); padding: 1rem; border-radius: 12px;';
        chartDiv.innerHTML = `<canvas id="chart-${Date.now()}" style="max-height: 300px;"></canvas>`;
        msgDiv.querySelector('.message-content').appendChild(chartDiv);
        
        setTimeout(() => {
            const canvas = chartDiv.querySelector('canvas');
            renderMessageChart(canvas.id, chart);
        }, 100);
    }
    
    chatMessagesEl.scrollTop = chatMessagesEl.scrollHeight;
    lucide.createIcons();
}

function renderMessageChart(id, config) {
    const ctx = document.getElementById(id).getContext('2d');
    new Chart(ctx, {
        type: config.type || 'bar',
        data: {
            labels: config.labels,
            datasets: [{
                label: config.label || 'Metric',
                data: config.data,
                backgroundColor: config.type === 'pie' ?
                    ['#f97316', '#0ea5e9', '#10b981', '#ef4444'] : '#f97316',
                borderColor: 'transparent'
            }]
        },
        options: {
            responsive: true,
            plugins: { legend: { display: config.type === 'pie', labels: { color: '#fff' } } },
            scales: config.type === 'bar' ? {
                y: { ticks: { color: '#94a3b8' }, grid: { color: 'rgba(255,255,255,0.05)' } },
                x: { ticks: { color: '#94a3b8' }, grid: { display: false } }
            } : {}
        }
    });
}
