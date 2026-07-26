package tui

import (
	"bytes"
	"context"
	"fmt"
	"os"
	"runtime"
	"strings"

	"github.com/charmbracelet/bubbles/spinner"
	"github.com/charmbracelet/bubbles/textinput"
	tea "github.com/charmbracelet/bubbletea"
	"github.com/charmbracelet/lipgloss"

	"aicon/internal/application/usecase"
)

type bubbleModel struct {
	ctx          context.Context
	app          *usecase.App
	input        textinput.Model
	spinner      spinner.Model
	width        int
	height       int
	logWidth     int
	logHeight    int
	scrollOffset int
	history      []string
	running      bool
	err          error
}

type commandFinishedMsg struct {
	output string
	err    error
}

var (
	titleStyle = lipgloss.NewStyle().
			Bold(true).
			Foreground(lipgloss.Color("230")).
			Background(lipgloss.Color("62")).
			Padding(0, 1)
	helpStyle = lipgloss.NewStyle().
			Foreground(lipgloss.Color("241"))
	promptStyle = lipgloss.NewStyle().
			Foreground(lipgloss.Color("39")).
			Bold(true)
	errorStyle = lipgloss.NewStyle().
			Foreground(lipgloss.Color("203"))
	statusStyle = lipgloss.NewStyle().
			Foreground(lipgloss.Color("214")).
			Bold(true)
)

func runBubbleTea(ctx context.Context, app *usecase.App, in *os.File, out *os.File) error {
	ti := textinput.New()
	ti.Placeholder = "chat hello"
	ti.Prompt = "aicon > "
	ti.PromptStyle = promptStyle
	ti.Focus()
	ti.CharLimit = 512

	sp := spinner.New()
	sp.Spinner = spinner.Dot
	sp.Style = statusStyle

	model := bubbleModel{
		ctx:       ctx,
		app:       app,
		input:     ti,
		spinner:   sp,
		width:     80,
		height:    24,
		logWidth:  80,
		logHeight: 18,
		history: []string{
			"Welcome to AI Concierge.",
			"Commands: add <memo>, recent, ask <question>, chat <message>, delete <number|last>, setup-llm, fix <number|last> <correction>, quit",
		},
	}
	model.scrollToBottom()

	program := tea.NewProgram(
		model,
		tea.WithInput(in),
		tea.WithOutput(out),
		tea.WithAltScreen(),
		tea.WithMouseCellMotion(),
	)
	_, err := program.Run()
	return err
}

func (m bubbleModel) Init() tea.Cmd {
	return textinput.Blink
}

func (m bubbleModel) Update(msg tea.Msg) (tea.Model, tea.Cmd) {
	var cmds []tea.Cmd
	switch msg := msg.(type) {
	case tea.WindowSizeMsg:
		m.width = max(24, msg.Width)
		m.height = max(10, msg.Height)
		m.logWidth = max(24, msg.Width)
		m.logHeight = max(4, msg.Height-6)
		m.input.Width = max(20, msg.Width-12)
		m.scrollToBottom()
	case commandFinishedMsg:
		m.running = false
		if msg.err != nil {
			m.err = msg.err
			m.history = append(m.history, "error: "+msg.err.Error())
		} else {
			m.err = nil
			output := strings.TrimRight(msg.output, "\n")
			if output == "" {
				output = "ok"
			}
			m.history = append(m.history, output)
		}
		m.scrollToBottom()
	case tea.MouseMsg:
		switch msg.Type {
		case tea.MouseWheelUp:
			m.scrollBy(-3)
			return m, nil
		case tea.MouseWheelDown:
			m.scrollBy(3)
			return m, nil
		}
	case tea.KeyMsg:
		switch msg.String() {
		case "ctrl+c", "esc":
			return m, tea.Quit
		case "up":
			m.scrollBy(-1)
			return m, nil
		case "down":
			m.scrollBy(1)
			return m, nil
		case "pgup":
			m.scrollBy(-m.logHeight)
			return m, nil
		case "pgdown":
			m.scrollBy(m.logHeight)
			return m, nil
		case "home":
			m.scrollOffset = 0
			return m, nil
		case "end":
			m.scrollToBottom()
			return m, nil
		case "enter":
			if m.running {
				m.err = fmt.Errorf("AI response is still running")
				return m, nil
			}
			line := normalizeInputLine(m.input.Value())
			m.input.SetValue("")
			if line == "" {
				return m, nil
			}
			if line == "quit" || line == "exit" {
				return m, tea.Quit
			}
			m.history = append(m.history, "aicon > "+line)
			m.running = true
			m.err = nil
			m.scrollToBottom()
			return m, tea.Batch(m.spinner.Tick, runLineCmd(m.ctx, m.app, line))
		}
	}

	var cmd tea.Cmd
	m.input, cmd = m.input.Update(msg)
	cmds = append(cmds, cmd)
	if m.running {
		m.spinner, cmd = m.spinner.Update(msg)
		cmds = append(cmds, cmd)
	}
	return m, tea.Batch(cmds...)
}

func (m bubbleModel) View() string {
	body := renderLogBox(m.visibleLogLines(), m.logWidth)
	footerText := fmt.Sprintf("Enter: run  Up/Down/PgUp/PgDn/Home/End: scroll  Esc/Ctrl+C: quit  %.0f%%", m.scrollPercent()*100)
	footer := helpStyle.Render(truncateRunes(footerText, max(1, m.width)))
	if m.err != nil {
		footer = errorStyle.Render(truncateRunes(m.err.Error(), max(1, m.width)))
	}

	status := " "
	if m.running {
		status = statusStyle.Render(m.spinner.View()+" AI\u56de\u7b54\u6e96\u5099\u4e2d")
	}

	parts := []string{
		titleStyle.Render("AI Concierge"),
		body,
		status,
		m.input.View(),
		footer,
	}
	return lipgloss.JoinVertical(lipgloss.Left, parts...)
}

func runLineCmd(ctx context.Context, app *usecase.App, line string) tea.Cmd {
	return func() tea.Msg {
		var buf bytes.Buffer
		err := runCommand(ctx, app, strings.Fields(line), strings.NewReader(""), &buf)
		return commandFinishedMsg{output: buf.String(), err: err}
	}
}

func (m *bubbleModel) scrollBy(delta int) {
	m.scrollOffset += delta
	m.clampScroll()
}

func (m *bubbleModel) scrollToBottom() {
	m.scrollOffset = m.maxScrollOffset()
}

func (m *bubbleModel) clampScroll() {
	if m.scrollOffset < 0 {
		m.scrollOffset = 0
	}
	if maxOffset := m.maxScrollOffset(); m.scrollOffset > maxOffset {
		m.scrollOffset = maxOffset
	}
}

func (m bubbleModel) maxScrollOffset() int {
	lines := m.wrappedLogLines()
	return max(0, len(lines)-m.logHeight)
}

func (m bubbleModel) scrollPercent() float64 {
	maxOffset := m.maxScrollOffset()
	if maxOffset == 0 {
		return 1
	}
	return float64(m.scrollOffset) / float64(maxOffset)
}

func (m bubbleModel) visibleLogLines() []string {
	lines := m.wrappedLogLines()
	start := m.scrollOffset
	if start > len(lines) {
		start = len(lines)
	}
	end := start + m.logHeight
	if end > len(lines) {
		end = len(lines)
	}
	visible := append([]string{}, lines[start:end]...)
	for len(visible) < m.logHeight {
		visible = append(visible, "")
	}
	return visible
}

func (m bubbleModel) wrappedLogLines() []string {
	contentWidth := max(4, m.logWidth-4)
	return wrapLogLines(strings.Join(m.history, "\n\n"), contentWidth)
}

func wrapLogLines(content string, width int) []string {
	width = max(4, width)
	var wrapped []string
	for _, line := range strings.Split(content, "\n") {
		if line == "" {
			wrapped = append(wrapped, "")
			continue
		}

		var current strings.Builder
		currentWidth := 0
		for _, r := range line {
			rw := runeDisplayWidth(r)
			if currentWidth > 0 && currentWidth+rw > width {
				wrapped = append(wrapped, strings.TrimRight(current.String(), " \t"))
				current.Reset()
				currentWidth = 0
				if r == ' ' || r == '\t' {
					continue
				}
			}
			current.WriteRune(r)
			currentWidth += rw
		}
		wrapped = append(wrapped, current.String())
	}
	return wrapped
}

func renderLogBox(lines []string, width int) string {
	width = max(8, width)
	innerWidth := max(4, width-4)
	border := "+" + strings.Repeat("-", innerWidth+2) + "+"
	out := make([]string, 0, len(lines)+2)
	out = append(out, border)
	for _, line := range lines {
		text := padRight(truncateRunes(line, innerWidth), innerWidth)
		out = append(out, "| "+text+" |")
	}
	out = append(out, border)
	return strings.Join(out, "\n")
}

func padRight(value string, width int) string {
	padding := width - displayWidth(value)
	if padding <= 0 {
		return value
	}
	return value + strings.Repeat(" ", padding)
}

func truncateRunes(value string, width int) string {
	if displayWidth(value) <= width {
		return value
	}
	if width <= 1 {
		return "~"
	}
	var out strings.Builder
	used := 0
	limit := width - 1
	for _, r := range value {
		rw := runeDisplayWidth(r)
		if used+rw > limit {
			break
		}
		out.WriteRune(r)
		used += rw
	}
	return out.String() + "~"
}

func displayWidth(value string) int {
	width := 0
	for _, r := range value {
		width += runeDisplayWidth(r)
	}
	return width
}

func runeDisplayWidth(r rune) int {
	if r == '\t' {
		return 4
	}
	if r < 0x20 {
		return 0
	}
	if r >= 0x1100 && (r <= 0x115f || r == 0x2329 || r == 0x232a ||
		(r >= 0x2e80 && r <= 0xa4cf) || (r >= 0xac00 && r <= 0xd7a3) ||
		(r >= 0xf900 && r <= 0xfaff) || (r >= 0xfe10 && r <= 0xfe19) ||
		(r >= 0xfe30 && r <= 0xfe6f) || (r >= 0xff00 && r <= 0xff60) ||
		(r >= 0xffe0 && r <= 0xffe6)) {
		return 2
	}
	return 1
}

func isTerminal(file *os.File) bool {
	stat, err := file.Stat()
	if err != nil {
		return false
	}
	if stat.Mode()&os.ModeCharDevice == 0 {
		return false
	}
	return runtime.GOOS == "windows" || os.Getenv("TERM") != ""
}

func max(a int, b int) int {
	if a > b {
		return a
	}
	return b
}

func (m bubbleModel) String() string {
	return fmt.Sprintf("bubbleModel(history=%d)", len(m.history))
}
