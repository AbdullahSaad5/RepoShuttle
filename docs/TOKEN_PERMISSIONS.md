# Token Permissions

Create tokens at:

<https://github.com/settings/personal-access-tokens/new>

## Fine-grained source token

| Setting | Value |
| --- | --- |
| Resource owner | Source personal account |
| Repository access | Selected repositories, or all repositories |
| Contents | Read-only |

Choose all repositories when using the **copy all** option.

## Fine-grained destination token

| Setting | Value |
| --- | --- |
| Resource owner | Destination personal account |
| Repository access | All repositories |
| Administration | Read and write |
| Contents | Read and write |
| Workflows | Read and write |

The Administration permission creates repositories and updates their default
branch and archived state. Contents permits Git pushes. Workflows permits Git
pushes containing `.github/workflows` files.

## Classic-token fallback

Create classic tokens at:

<https://github.com/settings/tokens/new>

| Token | Public repositories only | Includes private repositories |
| --- | --- | --- |
| Source | `public_repo` | `repo` |
| Destination | `repo`, `workflow` | `repo`, `workflow` |

Classic tokens are broader than fine-grained tokens. Prefer fine-grained tokens,
use a short expiration, and revoke tokens after migration.
