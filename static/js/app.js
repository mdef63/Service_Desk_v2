// Service Desk: тема и канбан-доска.

(function () {
    'use strict';

    // --- Тёмная тема (data-bs-theme + localStorage) ---
    var root = document.documentElement;
    var toggle = document.getElementById('theme-toggle');
    var saved = localStorage.getItem('sd-theme');
    if (saved) {
        root.setAttribute('data-bs-theme', saved);
    }

    function updateToggleLabel() {
        if (!toggle) return;
        var theme = root.getAttribute('data-bs-theme');
        toggle.textContent = theme === 'dark' ? 'Светлая тема' : 'Тёмная тема';
    }
    updateToggleLabel();

    if (toggle) {
        toggle.addEventListener('click', function () {
            var next = root.getAttribute('data-bs-theme') === 'dark' ? 'light' : 'dark';
            root.setAttribute('data-bs-theme', next);
            localStorage.setItem('sd-theme', next);
            updateToggleLabel();
        });
    }

    // --- Канбан: перетаскивание карточек между колонками ---
    var columns = document.querySelectorAll('.kanban-column');
    if (!columns.length) return;

    function getCookie(name) {
        var match = document.cookie.match(new RegExp('(^| )' + name + '=([^;]+)'));
        return match ? decodeURIComponent(match[2]) : null;
    }

    columns.forEach(function (column) {
        column.addEventListener('dragover', function (event) {
            event.preventDefault();
            column.classList.add('kanban-drop-target');
        });
        column.addEventListener('dragleave', function () {
            column.classList.remove('kanban-drop-target');
        });
        column.addEventListener('drop', function (event) {
            event.preventDefault();
            column.classList.remove('kanban-drop-target');
            var cardId = event.dataTransfer.getData('text/plain');
            var newStatus = column.dataset.status;
            if (!cardId || !newStatus) return;

            var body = new URLSearchParams({
                csrfmiddlewaretoken: getCookie('csrftoken') || '',
                status: newStatus,
                next: 'kanban',
            });
            fetch('/service_desk/ticket/' + encodeURIComponent(cardId) + '/move/', {
                method: 'POST',
                headers: {'Content-Type': 'application/x-www-form-urlencoded'},
                body: body,
            }).then(function (response) {
                window.location.reload();
            });
        });
    });

    document.querySelectorAll('.kanban-card').forEach(function (card) {
        card.addEventListener('dragstart', function (event) {
            event.dataTransfer.setData('text/plain', card.dataset.ticketSlug);
        });
    });
})();
