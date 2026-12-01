import { useState } from 'react';
import { Alert, Button, Card, Center, PasswordInput, Stack, Text, TextInput, Title } from '@mantine/core';
import { useMutation } from '@tanstack/react-query';
import { ApiError, api } from '../api';

/**
 * Owner login.
 *
 * There is one owner and no registration, so this is a form and nothing else —
 * no sign-up link, no password reset, no "remember me". Credentials come from
 * the deployment's environment.
 */
export function LoginPage({ onSuccess }: { onSuccess: () => void }) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');

  const login = useMutation({
    mutationFn: () => api.login(username, password),
    onSuccess,
  });

  return (
    <Center mih="100vh" p="md">
      <Stack gap="lg" w={380}>
        <Stack gap={4} align="center">
          <Title order={1}>TrackLedger</Title>
          <Text c="dimmed" size="sm">
            Self-hosted music library reconciliation
          </Text>
        </Stack>

        <Card withBorder radius="md" padding="lg">
          <form
            onSubmit={(event) => {
              event.preventDefault();
              login.mutate();
            }}
          >
            <Stack gap="md">
              <TextInput
                label="Username"
                value={username}
                onChange={(event) => setUsername(event.currentTarget.value)}
                autoComplete="username"
                autoFocus
                required
              />
              <PasswordInput
                label="Password"
                value={password}
                onChange={(event) => setPassword(event.currentTarget.value)}
                autoComplete="current-password"
                required
              />

              {login.isError && (
                <Alert color="red" variant="light" title="Could not sign in">
                  {login.error instanceof ApiError
                    ? login.error.message
                    : 'Unexpected error. Check the API is reachable.'}
                </Alert>
              )}

              <Button type="submit" loading={login.isPending} fullWidth>
                Sign in
              </Button>
            </Stack>
          </form>
        </Card>

        <Text c="dimmed" size="xs" ta="center">
          Credentials are set by whoever deployed this stack, in
          <Text span ff="monospace" size="xs">
            {' '}
            TRACKLEDGER_OWNER_USERNAME
          </Text>{' '}
          and
          <Text span ff="monospace" size="xs">
            {' '}
            TRACKLEDGER_OWNER_PASSWORD
          </Text>
          . There is no account recovery.
        </Text>
      </Stack>
    </Center>
  );
}
