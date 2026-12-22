package bridge

import (
	"context"

	"go.mau.fi/whatsmeow/types"
)

// The Messenger device store does not implement WhatsApp WASA storage.
func (ds *DeviceStore) PutWASARootSecretID(ctx context.Context, chat types.JID, id types.MessageID) error {
	return unsupportedStoreOperation(ctx, "PutWASARootSecretID")
}

func (ds *DeviceStore) GetWASARootSecretID(ctx context.Context, chat types.JID) (types.MessageID, error) {
	return "", unsupportedStoreOperation(ctx, "GetWASARootSecretID")
}
