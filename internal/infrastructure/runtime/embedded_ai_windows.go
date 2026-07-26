//go:build windows && embed_ai

package runtime

import _ "embed"

//go:embed assets/aicon-ai.exe
var embeddedAI []byte

func embeddedAIBytes() []byte {
	return embeddedAI
}
